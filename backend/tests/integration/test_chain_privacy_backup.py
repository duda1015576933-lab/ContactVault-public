"""链路 4：隐私 / 备份集成（导出 → 恢复往返 + D-01 缺陷复现）。

D-01：损坏的 SQLite payload 会绕过 privacy.py:173 的「完整性校验失败」分支，
实际返回 500。本文件用不抛异常的 TestClient 把该行为钉住，作为回归证据，
同时断言「失败不污染现有数据、临时文件被清理」。
"""

from __future__ import annotations

import io
import sqlite3
import zipfile

import pytest

from app import config, db

CORRUPT = b"SQLite format 3\x00" + b"\x00" * 4096


def _zip(payload: bytes, name: str = "contactvault.db") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, payload)
    return buffer.getvalue()


def _sqlite_file(path, tables=("contacts", "messages", "facts")) -> bytes:
    conn = sqlite3.connect(path)
    try:
        for table in tables:
            conn.execute(f"create table {table}(id integer primary key)")
        conn.commit()
    finally:
        conn.close()
    return path.read_bytes()


def _counts(contact_id: int) -> dict:
    with db.connect() as conn:
        return {
            "contacts": conn.execute("select count(*) from contacts").fetchone()[0],
            "messages": conn.execute(
                "select count(*) from messages where contact_id = ?", (contact_id,)
            ).fetchone()[0],
            "facts": conn.execute(
                "select count(*) from facts where contact_id = ?", (contact_id,)
            ).fetchone()[0],
        }


def test_export_then_restore_roundtrip_keeps_data(client, seed):
    contact_id = seed("备份往返对象")
    with db.connect() as conn:
        conn.execute(
            "insert into facts(contact_id, field, value, confidence, source_type, quote,"
            " observed_at, status, created_at) values (?, '过敏', '花粉', 0.9, 'chat',"
            " '花粉过敏', '2026-01-01T10:00:00', 'active', '2026-01-01T10:00:01')",
            (contact_id,),
        )
        conn.commit()
    before = _counts(contact_id)
    assert before == {"contacts": 1, "messages": 2, "facts": 1}

    exported = client.get("/api/export")
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/zip")
    assert "attachment" in exported.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        assert set(archive.namelist()) == {"contactvault.db", "README.txt"}
        assert "contactvault.db 可用 sqlite3 打开" in archive.read("README.txt").decode("utf-8")

    # 破坏现场：清空当前库
    assert client.post("/api/data/reset", json={"confirm": "清空全部数据"}).status_code == 200
    assert client.get("/api/data/stats").json()["contacts"] == 0
    assert _counts(contact_id)["messages"] == 0

    restored = client.post(
        "/api/restore", content=exported.content, headers={"Content-Type": "application/zip"}
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["ok"] is True
    assert body["backup"].startswith("restore-") and body["backup"].endswith(".db")

    # 恢复后数据完整回来（含事实与消息）
    assert _counts(contact_id) == before
    assert client.get(f"/api/contacts/{contact_id}").json()["primary_name"] == "备份往返对象"
    assert client.get(f"/api/contacts/{contact_id}/profile").json()["total"] == 1

    # 自动备份保存的是「恢复前」的库：此刻应为空库
    backup_path = config.data_dir() / "backups" / body["backup"]
    assert backup_path.is_file()
    backup = sqlite3.connect(backup_path)
    try:
        assert backup.execute("select count(*) from contacts").fetchone()[0] == 0
    finally:
        backup.close()

    # 恢复会重置内存锁状态（否则新库大小写错位后仍显示锁定）
    assert client.get("/api/lock/status").json()["enabled"] is False


def test_restore_rejects_bad_archives_with_400(client, seed):
    contact_id = seed()
    assert _counts(contact_id)["messages"] == 2

    empty = client.post("/api/restore", content=b"", headers={"Content-Type": "application/zip"})
    assert empty.status_code == 400
    assert empty.json()["detail"] == "备份文件是空的"

    not_zip = client.post(
        "/api/restore", content=b"definitely not a zip", headers={"Content-Type": "application/zip"}
    )
    assert not_zip.status_code == 400
    assert not_zip.json()["detail"] == "不是有效的备份 zip"

    no_db = client.post(
        "/api/restore",
        content=_zip(b"anything", name="notes.txt"),
        headers={"Content-Type": "application/zip"},
    )
    assert no_db.status_code == 400
    assert no_db.json()["detail"] == "zip 里没有 contactvault.db"

    not_sqlite = client.post(
        "/api/restore", content=_zip(b"hello world"), headers={"Content-Type": "application/zip"}
    )
    assert not_sqlite.status_code == 400
    assert not_sqlite.json()["detail"] == "contactvault.db 不是 SQLite 文件"

    missing_tables = client.post(
        "/api/restore",
        content=_zip(_sqlite_file(config.data_dir() / "partial.db", tables=("contacts",))),
        headers={"Content-Type": "application/zip"},
    )
    assert missing_tables.status_code == 400
    assert "备份缺少数据表" in missing_tables.json()["detail"]
    assert "facts" in missing_tables.json()["detail"]

    # 全部失败路径都不能动现有数据
    assert _counts(contact_id)["messages"] == 2


def test_restore_refused_while_extract_task_active(client, seed):
    contact_id = seed()
    with db.connect() as conn:
        conn.execute(
            "insert into extract_tasks(id, contact_id, status) values ('running-task', ?, 'running')",
            (contact_id,),
        )
        conn.commit()

    exported = client.get("/api/export").content
    refused = client.post(
        "/api/restore", content=exported, headers={"Content-Type": "application/zip"}
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == "抽取任务进行中，请先暂停或等它结束"

    with db.connect() as conn:
        conn.execute("update extract_tasks set status = 'done' where id = 'running-task'")
        conn.commit()
    allowed = client.post(
        "/api/restore", content=exported, headers={"Content-Type": "application/zip"}
    )
    assert allowed.status_code == 200


def test_D01_corrupt_sqlite_backup_returns_400_and_keeps_live_data(raw_client, seed):
    """D-01 已修复：损坏 SQLite 备份必须 400，且不得污染现有库。"""
    contact_id = seed("损坏备份的受害者")
    before = _counts(contact_id)
    assert before == {"contacts": 1, "messages": 2, "facts": 0}

    response = raw_client.post(
        "/api/restore", content=_zip(CORRUPT), headers={"Content-Type": "application/zip"}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "备份数据库完整性校验失败"

    # 数据安全：失败发生在覆盖之前，现有库未被污染，临时文件被 finally 清理
    assert _counts(contact_id) == before
    assert list(config.data_dir().glob(".restore-*.db")) == []
    assert raw_client.get(f"/api/contacts/{contact_id}").status_code == 200