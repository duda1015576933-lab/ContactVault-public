from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import messages as rm
from app.repo import sources as rs


def _seed() -> int:
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "搜索对象")
        sid = rs.create_source(conn, "chat", "s.csv")
        rm.insert_messages(
            conn,
            cid,
            sid,
            [
                ("2024-01-05T10:00:00", "them", "周末去爬山吗"),
                ("2025-06-01T10:00:00", "them", "公司楼下新开了家咖啡馆"),
                ("2026-01-02T10:00:00", "me", "爬山记得带我"),
            ],
        )
        rf.insert_fact(
            conn, cid, "活动偏好", "爬山", 0.9, "周末去爬山吗", "2024-01-05T10:00:00", "active"
        )
        rf.insert_fact(
            conn, cid, "饮食忌口", "不吃香菜", 0.9, "不要香菜", "2026-01-02T10:00:00", "active"
        )
    return cid


def test_message_search_paging(tmp_data):
    _seed()
    client = TestClient(app)
    first = client.get("/api/search?q=爬山&limit=1").json()
    assert first["total"] == 2
    assert first["has_more"] is True
    second = client.get("/api/search?q=爬山&limit=1&offset=1").json()
    assert second["has_more"] is False
    assert first["items"][0]["message_id"] != second["items"][0]["message_id"]


def test_message_search_date_range(tmp_data):
    _seed()
    body = TestClient(app).get("/api/search?q=公司&from_ts=2025-01-01").json()
    assert body["total"] == 1
    body = TestClient(app).get("/api/search?q=爬山&to_ts=2024-12-31").json()
    assert body["total"] == 1


def test_fact_search_by_field(tmp_data):
    cid = _seed()
    client = TestClient(app)
    body = client.get("/api/search/facts?q=香菜").json()
    assert body["total"] == 1
    assert body["items"][0]["field"] == "饮食忌口"
    assert body["items"][0]["contact_id"] == cid
    body = client.get("/api/search/facts?q=爬山&field=活动偏好").json()
    assert body["total"] == 1
    assert client.get("/api/search/facts?q=爬山&field=饮食忌口").json()["total"] == 0
