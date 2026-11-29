"""数据大盘与「清空档案」接口。

reset 是不可逆操作，必须先校验确认文案，且只清数据、保留设置。
stats 的分母定义（排除演示/服务号/归档）直接决定用户看到的数量，容易被改错。
"""

from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import config, db
from app.api import data as data_api
from app.main import app
from app.repo import settings as rs


@pytest.fixture
def client(tmp_data):
    db.init_db()
    return TestClient(app)


def _contact(conn, name, *, tier="unknown", archived=0, demo=0):
    cur = conn.execute(
        "insert into contacts(primary_name, created_at, updated_at, tier, archived, is_demo)"
        " values (?, '2024-01-01T00:00:00', '2024-01-01T00:00:00', ?, ?, ?)",
        (name, tier, archived, demo),
    )
    conn.commit()
    return int(cur.lastrowid)


def _message(conn, contact_id, text="正文"):
    conn.execute(
        "insert into messages(contact_id, source_id, ts, sender, text, sha1)"
        " values (?, 1, '2024-01-01T10:00:00', 'them', ?, ?)",
        (contact_id, text, f"sha-{contact_id}-{text}"),
    )
    conn.commit()


def _fact(conn, contact_id, status="active", field="职业", value="学生"):
    conn.execute(
        "insert into facts(contact_id, field, value, confidence, source_type, status, created_at)"
        " values (?, ?, ?, 0.9, 'chat', ?, '2024-01-01T00:00:00')",
        (contact_id, field, value, status),
    )
    conn.commit()


def _seed_stats():
    conn = db.connect()
    try:
        conn.execute(
            "insert into sources(kind, path, imported_at) values ('chat', 'x.csv', '2024-01-01T00:00:00')"
        )
        conn.commit()
        normal = _contact(conn, "普通人")
        service = _contact(conn, "服务号", tier="service")
        archived = _contact(conn, "归档的人", archived=1)
        demo = _contact(conn, "演示数据", demo=1)
        _message(conn, normal, "a")
        _message(conn, normal, "b")
        _message(conn, service, "c")
        _message(conn, archived, "d")
        _message(conn, demo, "e")
        _fact(conn, normal, "active")
        _fact(conn, normal, "pending", field="家乡", value="福建")
        _fact(conn, archived, "active")
    finally:
        conn.close()


def test_stats_excludes_demo_and_separates_service(client):
    _seed_stats()
    body = client.get("/api/data/stats").json()
    assert body["contacts"] == 2
    assert body["all_contacts"] == 1
    assert body["service"] == 1
    assert body["archived"] == 1
    assert body["messages"] == 5
    assert body["facts"] == 2  # 只统计 active


def test_stats_reports_database_size(client):
    _seed_stats()
    body = client.get("/api/data/stats").json()
    assert body["db_bytes"] == config.db_path().stat().st_size
    assert body["db_bytes"] > 0


def test_stats_tolerates_missing_database_file(client, monkeypatch):
    # 中间件也要连库，所以这里直接调用端点函数，只验证 stat 的兜底分支
    conn = db.connect()
    try:
        monkeypatch.setattr(config, "db_path", lambda: Path("Z:/definitely-missing/x.db"))
        body = data_api.stats(conn)
    finally:
        conn.close()
    assert body["db_bytes"] == 0


def test_reset_requires_exact_confirmation(client):
    _seed_stats()
    r = client.post("/api/data/reset", json={"confirm": "清空"})
    assert r.status_code == 400
    assert "清空全部数据" in r.json()["detail"]
    assert client.get("/api/data/stats").json()["messages"] == 5


def test_reset_clears_every_table_but_keeps_settings(client):
    _seed_stats()
    with db.connect() as conn:
        rs.set_setting(conn, "default_cycle_days", "45")

    r = client.post("/api/data/reset", json={"confirm": "清空全部数据"})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert "contacts" in r.json()["cleared"]

    body = client.get("/api/data/stats").json()
    assert (body["contacts"], body["messages"], body["facts"]) == (0, 0, 0)
    assert client.get("/api/settings/preferences").json()["default_cycle_days"] == 45
    assert set(client.get("/api/contacts/counts").json().values()) == {0}


def test_reset_resets_autoincrement_so_first_contact_is_one_again(client):
    _seed_stats()
    client.post("/api/data/reset", json={"confirm": "清空全部数据"})
    with db.connect() as conn:
        from app.repo import contacts as rc

        new_id = rc.create_contact(conn, "重新开始")
    assert new_id == 1


def test_data_path_masks_username(monkeypatch):
    username = "alice"
    monkeypatch.setenv("USERNAME", username)
    monkeypatch.delenv("USER", raising=False)
    monkeypatch.setattr(
        config,
        "db_path",
        lambda: Path("C:/Users") / username / "ContactVault" / "contactvault.db",
    )
    body = data_api.data_path()
    assert username not in body["display"]
    assert "…" in body["display"]
    assert username in body["path"]
    assert body["dir"] == str(config.data_dir())


def test_data_path_without_username_leaves_path_untouched(client, monkeypatch):
    monkeypatch.delenv("USERNAME", raising=False)
    monkeypatch.delenv("USER", raising=False)
    body = client.get("/api/data/path").json()
    assert body["display"] == body["path"]


def test_open_folder_reports_missing_directory(monkeypatch):
    monkeypatch.setattr(config, "data_dir", lambda: Path("Z:/nope-not-here"))
    with pytest.raises(HTTPException) as excinfo:
        data_api.open_folder()
    assert excinfo.value.status_code == 400
    assert "数据目录还不存在" in excinfo.value.detail


def test_open_folder_opens_resolved_directory(client, monkeypatch):
    opened = []
    monkeypatch.setattr(data_api.sys, "platform", "win32")
    monkeypatch.setattr(data_api.os, "startfile", lambda path: opened.append(path))
    r = client.post("/api/data/open-folder")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "path": str(config.data_dir())}
    assert opened == [str(config.data_dir())]


def test_open_folder_wraps_os_error(client, monkeypatch):
    def boom(path):
        raise OSError("没有权限")

    monkeypatch.setattr(data_api.sys, "platform", "win32")
    monkeypatch.setattr(data_api.os, "startfile", boom)
    r = client.post("/api/data/open-folder")
    assert r.status_code == 500
    assert "打不开目录" in r.json()["detail"]


@pytest.mark.parametrize(
    "platform,command_prefix",
    [("darwin", "open "), ("linux", "xdg-open ")],
)
def test_open_folder_uses_platform_command(monkeypatch, platform, command_prefix):
    commands = []
    monkeypatch.setattr(data_api.sys, "platform", platform)
    monkeypatch.setattr(data_api.os, "system", lambda cmd: commands.append(cmd) or 0)

    body = data_api.open_folder()

    assert body["ok"] is True
    assert commands == [f'{command_prefix}"{config.data_dir()}"']