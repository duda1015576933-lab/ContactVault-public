import sqlite3

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import contacts as rc
from app.repo import messages as rm
from app.repo import sources as rs


def _seed_two():
    with db.connect() as conn:
        a = rc.create_contact(conn, "甲一")
        b = rc.create_contact(conn, "乙二")
        sid = rs.create_source(conn, "chat", "seed.csv")
        rm.insert_messages(conn, a, sid, [("2024-01-01T10:00:00", "them", "甲的消息")])
        rm.insert_messages(conn, b, sid, [("2024-01-01T10:01:00", "them", "乙的消息")])
    return a, b


def test_contacts_total_respects_query(tmp_data):
    db.init_db()
    _seed_two()
    body = TestClient(app).get("/api/contacts", params={"q": "甲"}).json()
    assert body["total"] == 1 and len(body["items"]) == 1


def test_search_total_is_not_capped_by_limit(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "大批量")
        sid = rs.create_source(conn, "chat", "b.csv")
        rm.insert_messages(
            conn,
            cid,
            sid,
            [(f"2024-02-01T10:00:{i % 60:02d}", "them", f"周末去爬山{i}") for i in range(60)],
        )
    body = TestClient(app).get("/api/search", params={"q": "爬山", "limit": 10}).json()
    assert body["total"] == 60
    assert len(body["items"]) == 10


def test_messages_contact_index_exists(tmp_data):
    db.init_db()
    with db.connect() as conn:
        names = {r["name"] for r in conn.execute("select name from sqlite_master where type='index'")}
    assert "idx_messages_contact" in names