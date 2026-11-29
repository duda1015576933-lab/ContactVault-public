"""链路 1：导入 → 抽取任务 → 事实落地 → 画像 → 导出/恢复（端到端）。

每个断言都落到真实状态：HTTP 响应体 + SQLite 表行 + 业务字段值，而不是只看 200。
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from _it_helpers import chat_rows, upload_csv, wait_task

from app import config, db
from app.api import extract as extract_api


def _facts(client, contact_id: int, status: str | None = None) -> list[dict]:
    suffix = f"?status={status}" if status else ""
    response = client.get(f"/api/contacts/{contact_id}/facts{suffix}")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_import_extract_profile_export_restore_chain(client):
    # ---- 1. 上传：文件落到隔离的数据目录 ----
    rows = chat_rows()
    uploaded = upload_csv(client, rows=rows)
    uploaded_path = Path(uploaded["path"])
    assert uploaded_path.is_file()
    assert str(uploaded_path).startswith(str(config.data_dir()))
    assert uploaded["stem"] == "chat"
    assert uploaded["size"] == uploaded_path.stat().st_size

    # ---- 2. 预览：识别 CSV 并给出可用的字段映射 ----
    preview = client.post("/api/import/preview", json={"path": uploaded["path"]})
    assert preview.status_code == 200, preview.text
    preview_data = preview.json()
    assert preview_data["kind"] == "csv"
    assert preview_data["total_rows"] == 2
    assert preview_data["mapping"] == {"ts": "时间", "sender": "发送人", "text": "内容"}
    assert [row["sender"] for row in preview_data["sample"]] == ["我", "对方"]
    assert "准备科目三" in preview_data["sample"][1]["text"]
    # upload 返回的 stem 与 preview 的 contact_guess 统一为原文件名。
    assert preview_data["contact_guess"] == uploaded["stem"] == "chat"
    assert preview_data["warnings"] == []

    # ---- 3. 提交：消息与导入记录真正入库 ----
    contact_name = "集成测试-张三"
    commit = client.post(
        "/api/import/commit",
        json={
            "path": uploaded["path"],
            "mapping": preview_data["mapping"],
            "contact_id": None,
            "contact_name": contact_name,
            "new_contact": True,
        },
    )
    assert commit.status_code == 200, commit.text
    commit_data = commit.json()
    contact_id = commit_data["contact_id"]
    assert commit_data["created_contact"] is True
    assert commit_data["ambiguous_existing"] is False
    assert (commit_data["inserted"], commit_data["skipped"]) == (2, 0)

    with db.connect() as conn:
        assert conn.execute(
            "select count(*) from messages where contact_id = ?", (contact_id,)
        ).fetchone()[0] == 2
        assert conn.execute("select count(*) from sources").fetchone()[0] == 1
        run = conn.execute("select inserted, skipped from import_runs").fetchone()
        assert tuple(run) == (2, 0)
        last_contact_at = conn.execute(
            "select last_contact_at from contacts where id = ?", (contact_id,)
        ).fetchone()[0]
        # refresh_last_contact 用「最新一条消息的 ts」推进 last_contact_at；
        # 合成数据的时间戳是确定的，因此这里必须精确等于最后一条（不是仅非空）。
        assert last_contact_at == rows[-1][0]

    # 同一文件重复提交（归入同一联系人）：全部按 sha1 去重
    again = client.post(
        "/api/import/commit",
        json={
            "path": uploaded["path"],
            "mapping": preview_data["mapping"],
            "contact_id": contact_id,
            "contact_name": None,
            "new_contact": False,
        },
    )
    assert again.status_code == 200
    assert (again.json()["inserted"], again.json()["skipped"]) == (0, 2)

    # ---- 4. 触发后台抽取任务（假模型返回 1 条高置信 + 1 条低置信事实） ----
    scripted = _install_provider(
        [
            {"field": "正在忙的事", "value": "准备科目三", "quote": "准备科目三", "confidence": 0.92},
            {"field": "过敏", "value": "紫外线过敏", "quote": "紫外线过敏", "confidence": 0.5},
        ]
    )
    started = client.post(
        f"/api/extract/tasks/contacts/{contact_id}",
        json={"months": 12, "max_messages": 50},
    )
    assert started.status_code == 200, started.text
    task = started.json()
    assert task["status"] in ("queued", "running")
    assert task["duplicate"] is False

    # ---- 5. 轮询到完成，并核对任务表/事实表/水位 ----
    finished = wait_task(client, task["id"])
    assert finished["status"] == "done", finished
    assert finished["inserted"] == 1
    assert finished["pending"] == 1
    assert finished["dropped"] == 0
    assert finished["messages"] == 2
    assert len(scripted.calls) == 1  # 两条消息合成一个切片

    with db.connect() as conn:
        fact_rows = {
            row["field"]: dict(row)
            for row in conn.execute(
                "select field, value, status, quote, observed_at, source_id, valid_until"
                " from facts where contact_id = ?",
                (contact_id,),
            )
        }
        assert set(fact_rows) == {"正在忙的事", "过敏"}
        assert fact_rows["正在忙的事"]["status"] == "active"
        assert fact_rows["正在忙的事"]["value"] == "准备科目三"
        assert fact_rows["正在忙的事"]["valid_until"] is not None  # ephemeral 带 TTL
        assert fact_rows["过敏"]["status"] == "pending"
        assert fact_rows["过敏"]["source_id"] is not None  # 指回消息 id

        watermark = conn.execute(
            "select extracted_until, extracted_until_id from contacts where id = ?",
            (contact_id,),
        ).fetchone()
        assert watermark["extracted_until"] is not None
        assert watermark["extracted_until_id"] is not None

        task_row = conn.execute(
            "select status, total, done, finished_at from extract_tasks where id = ?",
            (task["id"],),
        ).fetchone()
        assert task_row["status"] == "done"
        assert task_row["done"] >= 1
        assert task_row["total"] >= task_row["done"]
        assert task_row["finished_at"]

    # ---- 6. 画像只展示 active；待确认事实可人工采用 ----
    profile = client.get(f"/api/contacts/{contact_id}/profile").json()
    assert profile["total"] == 1
    assert profile["expired_total"] == 0
    modules = {module["module"]: module for module in profile["modules"]}
    assert "近况" in modules
    fields = {item["field"]: item for item in modules["近况"]["fields"]}
    assert fields["正在忙的事"]["value"] == "准备科目三"
    assert fields["正在忙的事"]["quote"] == "准备科目三"
    assert fields["正在忙的事"]["history_count"] == 0
    assert fields["正在忙的事"]["volatility"] == "ephemeral"

    pending = _facts(client, contact_id, "pending")
    assert len(pending) == 1
    assert pending[0]["legacy"] is False
    assert client.post(f"/api/facts/{pending[0]['id']}/accept").json() == {"ok": True}

    profile_after = client.get(f"/api/contacts/{contact_id}/profile").json()
    assert profile_after["total"] == 2
    assert {
        item["field"] for module in profile_after["modules"] for item in module["fields"]
    } == {"正在忙的事", "过敏"}

    # ---- 7. 增量语义：水位之后没有新消息时，任务立即完成且不再调用模型 ----
    incremental = client.post(f"/api/extract/tasks/contacts/{contact_id}", json={}).json()
    incremental_done = wait_task(client, incremental["id"])
    assert incremental_done["status"] == "done"
    assert incremental_done["messages"] == 0
    assert incremental_done["inserted"] == 0
    assert len(scripted.calls) == 1  # 没有第二次模型调用

    estimate = client.get(f"/api/extract/contacts/{contact_id}/estimate").json()
    assert estimate["messages"] == 0
    assert estimate["watermark"] is not None
    assert estimate["provider"]["kind"] in ("ollama", "cloud")

    # ---- 8. 导出 → 清空 → 恢复：画像随数据一起往返 ----
    exported = client.get("/api/export")
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        assert set(archive.namelist()) == {"contactvault.db", "README.txt"}
        assert "人脉档案数据导出" in archive.read("README.txt").decode("utf-8")

    reset = client.post("/api/data/reset", json={"confirm": "清空全部数据"})
    assert reset.status_code == 200
    assert client.get("/api/data/stats").json()["contacts"] == 0

    restored = client.post(
        "/api/restore",
        content=exported.content,
        headers={"Content-Type": "application/zip"},
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["ok"] is True
    assert restored.json()["backup"].startswith("restore-")

    profile_restored = client.get(f"/api/contacts/{contact_id}/profile").json()
    assert profile_restored["total"] == 2  # 人工采用后的状态也被备份下来
    assert client.get(f"/api/contacts/{contact_id}/facts").json()["items"]
    assert client.get("/api/data/stats").json()["messages"] == 2


def _install_provider(items: list[dict]):
    """把脚本化模型装进进程级单例（conftest 会在用例结束后自动复位）。"""
    from _it_helpers import ScriptedProvider

    provider = ScriptedProvider(items=items)
    extract_api.set_provider(provider)
    return provider


# --------------------------------------------------------------------- 异常/边界


def test_import_preview_and_commit_reject_bad_input(client, seed):
    seed()
    uploads = config.data_dir() / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    missing = client.post("/api/import/preview", json={"path": str(uploads / "nope.csv")})
    assert missing.status_code == 400
    assert "找不到文件" in missing.json()["detail"]

    # upload 与 preview 共用 UPLOAD_SUFFIXES（D-04 已统一）。
    markdown = uploads / "notes.md"
    markdown.write_text("2026-01-01 10:00:00 对方: 你好", encoding="utf-8")
    md_preview = client.post("/api/import/preview", json={"path": str(markdown)})
    assert md_preview.status_code == 200
    assert md_preview.json()["kind"] == "txt"
    assert md_preview.json()["total_rows"] == 1

    unsupported = uploads / "report.pdf"
    unsupported.write_bytes(b"%PDF-1.4")
    bad_kind = client.post("/api/import/preview", json={"path": str(unsupported)})
    assert bad_kind.status_code == 400
    assert "不支持的文件格式" in bad_kind.json()["detail"]

    # 上传：后缀白名单之外直接拒绝
    rejected = client.post(
        "/api/import/upload?name=payload.exe",
        content=b"MZ",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert rejected.status_code == 400
    detail = rejected.json()["detail"]
    assert "只支持" in detail and "md" in detail and "csv" in detail and "txt" in detail

    uploaded = upload_csv(client, name="edge.csv")
    mapping = {"ts": "时间", "sender": "发送人", "text": "内容"}
    ghost = client.post(
        "/api/import/commit",
        json={
            "path": uploaded["path"],
            "mapping": mapping,
            "contact_id": 9999,
            "contact_name": None,
            "new_contact": False,
        },
    )
    assert ghost.status_code == 400
    assert "联系人不存在" in ghost.json()["detail"]

    # 提交失败不能留下半截数据
    with db.connect() as conn:
        assert conn.execute("select count(*) from messages").fetchone()[0] == 2


def test_extract_rejects_unknown_contact_and_empty_window(client, seed):
    unknown = client.post("/api/extract/tasks/contacts/424242", json={})
    assert unknown.status_code == 404
    assert "联系人不存在" in unknown.json()["detail"]

    silent = client.get("/api/extract/contacts/424242/estimate")
    assert silent.status_code == 404

    # 联系人存在但没有消息：同步抽取应明确返回 0，而不是抛 500
    from app.repo import contacts as repo_contacts

    with db.connect() as conn:
        empty_id = repo_contacts.create_contact(conn, "没有聊过的人")

    response = client.post(f"/api/extract/contacts/{empty_id}", json={})
    assert response.status_code == 400
    assert "没有可抽取的聊天记录" in response.json()["detail"]

    block = client.get(f"/api/contacts/{empty_id}/profile").json()
    assert block["total"] == 0
    assert block["modules"] == []