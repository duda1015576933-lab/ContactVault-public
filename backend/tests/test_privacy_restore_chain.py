"""备份恢复的 4 层校验链：任务占用 → 体积 → zip 结构 → SQLite 内容 → 必备表。

任何一层漏掉都会让「恢复备份」变成把任意文件写进数据库、或恢复出半个库。
另外覆盖导出备份、备份轮转与恢复后重置锁状态。
"""

import io
import os
import sqlite3
import time
import zipfile

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import config, db
from app.api import lock as lock_api
from app.api import privacy
from app.main import app
from app.repo import contacts as rc
from app.repo import messages as rm
from app.repo import settings as rs
from app.repo import sources as rsources


def _zip(payload: bytes, name: str = "contactvault.db") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, payload)
    return buffer.getvalue()


def _sqlite_bytes(path, tables=("contacts", "messages", "facts")) -> bytes:
    conn = sqlite3.connect(path)
    try:
        for table in tables:
            conn.execute(f"create table {table}(id integer primary key)")
        conn.commit()
    finally:
        conn.close()
    return path.read_bytes()


@pytest.fixture
def client(tmp_data):
    db.init_db()
    return TestClient(app)


@pytest.fixture
def seeded(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "备份对象")
        sid = rsources.create_source(conn, "chat", "z.csv")
        rm.insert_messages(conn, cid, sid, [("2024-01-01T10:00:00", "them", "测试正文")])
    return cid


def _post(client, payload: bytes):
    return client.post(
        "/api/restore", content=payload, headers={"Content-Type": "application/zip"}
    )


# --------------------------------------------------------------- 校验链各层


def test_restore_refuses_while_extraction_task_is_running(client, tmp_data):
    with db.connect() as conn:
        conn.execute(
            "insert into extract_tasks(id, contact_id, status) values ('t1', 1, 'running')"
        )
        conn.commit()
    r = _post(client, b"whatever")
    assert r.status_code == 409
    assert "抽取任务进行中" in r.json()["detail"]


def test_restore_rejects_empty_body(client):
    r = _post(client, b"")
    assert r.status_code == 400
    assert r.json()["detail"] == "备份文件是空的"


def test_restore_rejects_oversized_body(client, monkeypatch):
    monkeypatch.setattr(privacy, "RESTORE_MAX_BYTES", 8)
    r = _post(client, b"x" * 9)
    assert r.status_code == 400
    assert "超过 300 MB" in r.json()["detail"]


def test_restore_rejects_non_zip_payload(client):
    r = _post(client, b"definitely not a zip")
    assert r.status_code == 400
    assert r.json()["detail"] == "不是有效的备份 zip"


def test_restore_rejects_zip_without_database_entry(client):
    r = _post(client, _zip(b"hello", name="notes.txt"))
    assert r.status_code == 400
    assert r.json()["detail"] == "zip 里没有 contactvault.db"


def test_restore_rejects_database_entry_over_limit(client, monkeypatch):
    # 高压缩率内容：外层 zip 足够小，能通过体积检查，但内部 db 超过上限
    monkeypatch.setattr(privacy, "RESTORE_MAX_BYTES", 500)
    payload = _zip(b"a" * 1000)
    assert len(payload) < 500
    r = _post(client, payload)
    assert r.status_code == 400
    assert r.json()["detail"] == "数据库超过 300 MB"


def test_restore_rejects_non_sqlite_payload(client):
    r = _post(client, _zip(b"not a database at all"))
    assert r.status_code == 400
    assert r.json()["detail"] == "contactvault.db 不是 SQLite 文件"


def test_restore_rejects_database_missing_required_tables(client, tmp_path):
    payload = _zip(_sqlite_bytes(tmp_path / "partial.db", tables=("contacts",)))
    r = _post(client, payload)
    assert r.status_code == 400
    assert "备份缺少数据表" in r.json()["detail"]
    assert "facts" in r.json()["detail"] and "messages" in r.json()["detail"]


def test_restore_rejects_corrupt_sqlite_without_touching_live_data(seeded, tmp_data):
    """D-01 已修复：损坏库必须 400，且不得污染现有库。"""
    # 保留 raise_server_exceptions=False：防退化，再变 500 时测试必须红。
    client = TestClient(app, raise_server_exceptions=False)
    corrupt = b"SQLite format 3\x00" + b"\x00" * 200
    r = _post(client, _zip(corrupt))
    assert r.status_code == 400
    assert r.json()["detail"] == "备份数据库完整性校验失败"
    assert client.get(f"/api/contacts/{seeded}").status_code == 200
    assert client.get("/api/search", params={"q": "测试正文"}).json()["total"] == 1
    assert not list(tmp_data.glob(".restore-*.db")), "失败后临时文件必须被清理"


def test_restore_rejects_truncated_sqlite_with_ok_header(seeded, tmp_data, tmp_path):
    """头 16 字节合法、页被截断：sqlite 抛 DatabaseError，必须收敛为 400。"""
    path = tmp_path / "truncated.db"
    conn = sqlite3.connect(path)
    try:
        conn.execute("create table payload(data blob)")
        conn.executemany(
            "insert into payload(data) values (?)", [(b"x" * 4096,) for _ in range(20)]
        )
        conn.commit()
    finally:
        conn.close()
    payload = path.read_bytes()[:4096]
    assert payload.startswith(b"SQLite format 3\x00")

    client = TestClient(app, raise_server_exceptions=False)
    r = _post(client, _zip(payload))
    assert r.status_code == 400
    assert r.json()["detail"] == "备份数据库完整性校验失败"
    assert not list(tmp_data.glob(".restore-*.db")), "失败后临时文件必须被清理"


# ------------------------------------------------------------------ 成功路径


def test_restore_roundtrip_restores_contact_and_creates_backup(seeded, tmp_data):
    client = TestClient(app)
    backup_zip = client.get("/api/export").content
    assert client.delete(f"/api/contacts/{seeded}?purge=true").status_code == 200
    assert client.get(f"/api/contacts/{seeded}").status_code == 404

    r = _post(client, backup_zip)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert r.json()["backup"].startswith("restore-")
    assert client.get(f"/api/contacts/{seeded}").status_code == 200

    backups = list((tmp_data / "backups").glob("restore-*.db"))
    assert len(backups) == 1
    assert not list(tmp_data.glob(".restore-*.db"))  # 临时文件必须清理


def test_restore_resets_lock_state(seeded, tmp_data):
    client = TestClient(app)
    backup_zip = client.get("/api/export").content
    lock_api._state.update(initialized=True, enabled=True, locked=False, fails=3, last=time.monotonic())

    assert _post(client, backup_zip).status_code == 200
    assert lock_api._state["fails"] == 0
    assert lock_api._state["enabled"] is False
    assert lock_api._state["locked"] is False


def test_restore_migrates_legacy_backup_without_mode_column(seeded, tmp_data, tmp_path):
    old_db = tmp_path / "old.db"
    conn = sqlite3.connect(old_db)
    try:
        conn.executescript(
            """
            create table contacts(
              id integer primary key,
              primary_name text not null,
              aliases_json text not null default '[]',
              wechat_id text,
              tags_json text not null default '[]',
              follow_cycle_days integer,
              last_contact_at text,
              next_due_at text,
              summary text,
              archived integer not null default 0,
              created_at text not null,
              updated_at text not null
            );
            create table messages(
              id integer primary key,
              contact_id integer not null,
              source_id integer not null,
              ts text not null,
              sender text not null,
              text text not null,
              sha1 text not null
            );
            create table facts(
              id integer primary key,
              contact_id integer not null,
              field text not null,
              value text not null,
              confidence real not null default 1.0,
              source_type text not null,
              source_id integer,
              quote text,
              observed_at text,
              status text not null default 'active',
              created_at text not null
            );
            create table extract_tasks(
              id text primary key,
              contact_id integer not null,
              status text not null default 'queued'
            );
            create table timeline_events(
              id integer primary key,
              contact_id integer not null,
              ts text not null,
              kind text not null,
              title text,
              detail text,
              source_id integer
            );
            insert into contacts(id, primary_name, created_at, updated_at)
              values (1, '旧备份联系人', '2025-01-01', '2025-01-01');
            insert into messages(id, contact_id, source_id, ts, sender, text, sha1)
              values (1, 1, 1, '2025-06-01T12:00:00', 'them', '你好', 'abc');
            """
        )
        conn.commit()
    finally:
        conn.close()

    client = TestClient(app)
    r = _post(client, _zip(old_db.read_bytes()))
    assert r.status_code == 200, r.text

    with db.connect() as live:
        task_cols = {row["name"] for row in live.execute("pragma table_info(extract_tasks)")}
        contact = live.execute(
            "select relation, last_contact_at from contacts where id = 1"
        ).fetchone()
    assert "mode" in task_cols
    assert contact["relation"] == "other"
    assert contact["last_contact_at"] == "2025-06-01T12:00:00"


def test_restore_prunes_old_backup_files(seeded, tmp_data):
    backups = tmp_data / "backups"
    backups.mkdir()
    for index in range(7):
        old = backups / f"restore-2024010{index}-000000.db"
        old.write_bytes(b"old")
        os.utime(old, (1_600_000_000 + index, 1_600_000_000 + index))

    client = TestClient(app)
    backup_zip = client.get("/api/export").content
    assert _post(client, backup_zip).status_code == 200

    remaining = sorted(backups.glob("restore-*.db"))
    assert len(remaining) == 5
    assert not (backups / "restore-20240100-000000.db").exists()
    assert not (backups / "restore-20240101-000000.db").exists()
    assert (backups / "restore-20240106-000000.db").exists()


def test_prune_backups_keeps_newest_five(tmp_data):
    folder = tmp_data / "backups"
    folder.mkdir()
    for index in range(7):
        path = folder / f"restore-old-{index}.db"
        path.write_bytes(b"x")
        os.utime(path, (1_600_000_000 + index, 1_600_000_000 + index))

    privacy._prune_backups(folder, keep=5)
    left = sorted(folder.glob("restore-*.db"), key=lambda p: p.stat().st_mtime)
    assert [path.name for path in left] == [f"restore-old-{index}.db" for index in range(2, 7)]


def test_prune_backups_tolerates_empty_folder(tmp_data):
    folder = tmp_data / "backups"
    folder.mkdir()
    privacy._prune_backups(folder)
    assert list(folder.iterdir()) == []


# ------------------------------------------------------------------- 导出


def test_export_requires_existing_database(tmp_data):
    # 中间件会先连库，这里直接调用端点函数验证「没有数据」分支
    with pytest.raises(HTTPException) as excinfo:
        privacy.export_archive()
    assert excinfo.value.status_code == 400
    assert "没有任何数据" in excinfo.value.detail


# ------------------------------------------------------------------ 偏好设置


def test_preferences_fall_back_when_stored_value_is_corrupt(client):
    with db.connect() as conn:
        rs.set_setting(conn, "quiet_days", "not-a-number")
        rs.set_setting(conn, "snooze_days", "")
    body = client.get("/api/settings/preferences").json()
    assert body == {"default_cycle_days": 30, "quiet_days": 90, "snooze_days": 7}


def test_preferences_reject_out_of_range_value(client):
    r = client.put("/api/settings/preferences", json={"quiet_days": 3})
    assert r.status_code == 400
    assert "需在 7–730 之间" in r.json()["detail"]


def test_preferences_accept_lower_and_upper_bounds(client):
    assert (
        client.put("/api/settings/preferences", json={"default_cycle_days": 1}).json()[
            "default_cycle_days"
        ]
        == 1
    )
    assert (
        client.put("/api/settings/preferences", json={"default_cycle_days": 365}).json()[
            "default_cycle_days"
        ]
        == 365
    )