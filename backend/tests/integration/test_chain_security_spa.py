"""链路 5：SPA 与安全集成。

- local_only 中间件：非本机 Host 一律 403（防 DNS rebinding / 局域网访问）
- SPA 兜底：深链接返回 index.html；`..%2f`、绝对路径、dist 外的同名文件都不能被读出来
- /api/import/preview|commit 接受任意绝对路径（本仓库/临时目录夹具验证行为，不碰系统敏感文件）
- upload 的文件名不能穿透到数据目录之外
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from app import config, db
from app import main as main_mod


def _dist(tmp_path, monkeypatch):
    """把 DIST 指向临时目录，旁边放一个「不该被读到」的文件。"""
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text('<!doctype html><div id="root">spa</div>', encoding="utf-8")
    (folder / "manifest.json").write_text('{"name": "ContactVault"}', encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP-SECRET-OUTSIDE-DIST", encoding="utf-8")
    monkeypatch.setattr(main_mod, "DIST", folder)
    return folder


# ------------------------------------------------------------------ local_only


@pytest.mark.parametrize(
    "host", ["evil.example.com", "localhost.evil.com", "10.0.0.8:8765", "192.168.1.5"]
)
def test_foreign_host_is_rejected_on_every_route(client, host):
    for path in ("/api/health", "/api/contacts", "/", "/contacts/1", "/import"):
        response = client.get(path, headers={"host": host})
        assert response.status_code == 403, (path, response.text)
        assert response.json() == {"detail": "仅允许本机访问"}


@pytest.mark.parametrize(
    "host", ["testserver", "127.0.0.1", "127.0.0.1:8765", "localhost:8765", "[::1]:8765"]
)
def test_loopback_hosts_are_allowed(client, host):
    assert client.get("/api/health", headers={"host": host}).json() == {"status": "ok"}


def test_host_check_runs_before_lock_check(client):
    """Host 非法时不应泄露「应用已锁定」这类内部状态。"""
    client.post("/api/lock/setup", json={"pin": "1234"})
    client.post("/api/lock/lock")
    blocked = client.get("/api/contacts", headers={"host": "evil.example.com"})
    assert blocked.status_code == 403
    assert "锁定" not in blocked.text


# ---------------------------------------------------------------------- SPA


def test_spa_serves_deep_links_and_real_files(client, tmp_path, monkeypatch):
    _dist(tmp_path, monkeypatch)
    deep = client.get("/contacts/42")
    assert deep.status_code == 200
    assert "spa" in deep.text
    assert deep.headers["cache-control"] == "no-store, must-revalidate"

    real = client.get("/manifest.json")
    assert real.status_code == 200
    assert real.json()["name"] == "ContactVault"


def test_spa_does_not_leak_files_outside_dist(client, tmp_path, monkeypatch):
    _dist(tmp_path, monkeypatch)
    for path in (
        "/%2e%2e/secret.txt",
        "/assets/../../secret.txt",
        "/..%2fsecret.txt",
        "/assets/%2e%2e/%2e%2e/secret.txt",
    ):
        response = client.get(path)
        # 任何形态的穿越都不得把 dist 之外的文件读出来
        assert "TOP-SECRET-OUTSIDE-DIST" not in response.text, path
        if response.status_code == 200:
            assert "spa" in response.text, path  # 一律回 index.html
        else:
            # /assets/* 由 StaticFiles 接管，越界时直接 404，同样不泄露
            assert response.status_code == 404, path
            assert path.startswith("/assets/"), path


def test_unknown_api_path_returns_json_404_not_index(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json() == {"detail": "接口不存在"}
    assert "spa" not in response.text


# ------------------------------------------------ 任意绝对路径读取（风险验证）


def test_import_preview_and_commit_reject_absolute_outside_path(client, app_env):
    """门禁：数据目录外的绝对路径必须被拒，且不得留下任何数据。"""
    outside = app_env / "outside-dir" / "private.csv"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_text(
        "时间,发送人,内容\n2026-02-01 10:00:00,对方,敏感内容-只应存在于本机\n",
        encoding="utf-8",
    )

    preview = client.post("/api/import/preview", json={"path": str(outside)})
    assert preview.status_code == 400, preview.text
    assert "不允许" in preview.json()["detail"]
    assert "敏感内容-只应存在于本机" not in preview.text

    commit = client.post(
        "/api/import/commit",
        json={
            "path": str(outside),
            "mapping": {"ts": "时间", "sender": "发送人", "text": "内容"},
            "contact_id": None,
            "contact_name": "越界读取对象",
            "new_contact": True,
        },
    )
    assert commit.status_code == 400, commit.text
    with db.connect() as conn:
        assert conn.execute("select count(*) from contacts").fetchone()[0] == 0
        assert conn.execute("select count(*) from messages").fetchone()[0] == 0


# --------------------------------------- D-05 守护：越界路径必须被拒绝（门禁）
# 白名单已实现：只允许 data_dir/uploads 及其子目录。
# 门禁断言与 docs/导入路径与取消语义.md §1 保持同步。

PATH_POLICY_MARKERS = ("不允许", "越界", "仅允许", "白名单", "数据目录")


def _outside_csv(app_env) -> Path:
    """在数据目录之外放一个可解析的 CSV（合成内容，不涉及系统文件）。"""
    outside = app_env / "outside-dir" / "private.csv"
    outside.parent.mkdir(parents=True, exist_ok=True)
    if not outside.exists():
        outside.write_text(
            "时间,发送人,内容\n2026-02-01 10:00:00,对方,敏感内容-只应存在于本机\n",
            encoding="utf-8",
        )
    return outside


def _assert_path_rejected(response, case: str) -> None:
    """门禁语义：既要被拒（400/403），也要给出「越界/不允许」这类可操作原因。"""
    assert response.status_code in (400, 403), (
        f"{case} 未被拒绝：{response.status_code} {response.text[:200]}"
    )
    detail = response.json().get("detail", "")
    assert any(marker in detail for marker in PATH_POLICY_MARKERS), (
        f"{case} 虽返回 {response.status_code}，但不是路径越界语义：{detail!r}"
    )


@pytest.mark.parametrize(
    "case,build_path",
    [
        ("absolute-outside-data-dir", lambda app_env: str(_outside_csv(app_env))),
        (
            "dot-dot-traversal",
            lambda app_env: str(
                config.data_dir() / "uploads" / ".." / "outside-dir" / "private.csv"
            ),
        ),
        ("unc-path", lambda app_env: r"\\localhost\nonexistent-share\private.csv"),
        # 只对目录/后缀做判定，不读取系统文件内容（hosts 无受支持后缀）
        ("system-sensitive-dir", lambda app_env: r"C:\Windows\System32\drivers\etc\hosts"),
    ],
    ids=["absolute-outside-data-dir", "dot-dot-traversal", "unc-path", "system-sensitive-dir"],
)
def test_import_preview_outside_paths_must_be_rejected(client, app_env, case, build_path):
    # 让 `uploads/..` 这类路径的中间目录真实存在，确保测的是「白名单缺失」而不是「路径不存在」
    (config.data_dir() / "uploads").mkdir(parents=True, exist_ok=True)
    response = client.post("/api/import/preview", json={"path": build_path(app_env)})
    _assert_path_rejected(response, case)


def test_import_commit_outside_path_must_be_rejected(client, app_env):
    outside = _outside_csv(app_env)
    response = client.post(
        "/api/import/commit",
        json={
            "path": str(outside),
            "mapping": {"ts": "时间", "sender": "发送人", "text": "内容"},
            "contact_id": None,
            "contact_name": "越界提交对象",
            "new_contact": True,
        },
    )
    _assert_path_rejected(response, "commit-absolute-outside-data-dir")
    # 被拒时不允许留下任何联系人或消息
    with db.connect() as conn:
        assert conn.execute("select count(*) from contacts").fetchone()[0] == 0
        assert conn.execute("select count(*) from messages").fetchone()[0] == 0


def test_import_upload_cannot_escape_data_dir(client, app_env):
    traversal_name = "..%2f..%2fpwn.csv"
    response = client.post(
        f"/api/import/upload?name={traversal_name}",
        content="时间,发送人,内容\n2026-02-01 10:00:00,对方,hi\n".encode("utf-8"),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 200, response.text
    saved = Path(response.json()["path"]).resolve()
    uploads = (config.data_dir() / "uploads").resolve()
    assert saved.parent == uploads
    assert saved.is_file()
    # 落盘名保留清洗后的原名片段，但绝不出现路径分隔符
    assert ".." not in saved.name and "/" not in saved.name and "\\" not in saved.name
    assert "pwn" in saved.name
    # 数据目录之外没有被写入同名文件
    assert not (app_env.parent / "pwn.csv").exists()


def test_data_path_endpoint_reports_isolated_dir(client, app_env):
    body = client.get("/api/data/path").json()
    assert Path(body["dir"]).resolve() == app_env.resolve()
    assert body["path"].endswith("contactvault.db")
    assert Path(body["path"]).parent.resolve() == app_env.resolve()


def test_export_archive_contains_only_database(client, seed, app_env):
    """导出包不能把 uploads/ 等其他本地文件顺带带走（只读其自有快照）。"""
    seed()
    uploads = config.data_dir() / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    (uploads / "leave-me-alone.csv").write_text("机密,不该被导出\n", encoding="utf-8")

    exported = client.get("/api/export")
    assert exported.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        assert set(archive.namelist()) == {"contactvault.db", "README.txt"}
        dumped = archive.read("contactvault.db")
    assert b"leave-me-alone" not in dumped