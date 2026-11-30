import sqlite3

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import messages as rm


def _seed(tmp_data) -> int:
    db.init_db()
    with db.connect() as conn:
        contact_id = rc.create_contact(conn, "样例甲")
        source = conn.execute(
            "insert into sources(kind, path, imported_at) values (?, ?, ?)",
            ("txt", "chat.txt", "2026-01-01T00:00:00"),
        ).lastrowid
        conn.commit()
        rf.insert_fact(
            conn,
            contact_id,
            "所在城市",
            "广州",
            0.9,
            "我在广州",
            "2026-01-02T10:00:00",
            "active",
        )
        rm.insert_messages(
            conn,
            contact_id,
            int(source),
            [
                ("2026-01-02T10:00:00", "them", "我在广州"),
                ("2026-01-02T10:05:00", "me", "收到"),
            ],
        )
    return contact_id


def test_export_markdown_contains_profile_and_messages(tmp_data):
    contact_id = _seed(tmp_data)
    resp = TestClient(app).get(f"/api/contacts/{contact_id}/export.md")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/markdown")
    assert "filename*=UTF-8''" in resp.headers["content-disposition"]
    body = resp.text
    assert body.startswith("# 样例甲")
    assert "## 画像要点" in body
    assert "所在城市" in body and "广州" in body
    assert "## 最近消息" in body
    assert "收到" in body


def test_export_markdown_404_for_missing_contact(tmp_data):
    db.init_db()
    resp = TestClient(app).get("/api/contacts/9999/export.md")
    assert resp.status_code == 404


def test_export_markdown_handles_empty_profile(tmp_data):
    db.init_db()
    with db.connect() as conn:
        contact_id = rc.create_contact(conn, "空档")
    resp = TestClient(app).get(f"/api/contacts/{contact_id}/export.md")
    assert resp.status_code == 200
    assert "还没有已确认的画像要点" in resp.text
    assert "暂无消息" in resp.text