from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import contacts as rc
from app.repo import facts as rf


def _contact() -> int:
    with db.connect() as conn:
        return rc.create_contact(conn, "待确认组")


def _fact(cid: int, field: str, value: str, conf: float, status: str = "pending") -> int:
    with db.connect() as conn:
        return rf.insert_fact(
            conn, cid, field, value, conf, "原句", datetime.now().isoformat(timespec="seconds"), status
        )


def test_pending_groups_sorted_by_confidence(tmp_data):
    db.init_db()
    cid = _contact()
    _fact(cid, "所在城市", "样例城市甲", 0.5)
    _fact(cid, "所在城市", "南京", 0.9)
    _fact(cid, "生日", "3月26日", 0.6)
    body = TestClient(app).get(f"/api/contacts/{cid}/pending").json()
    groups = body["groups"]
    assert [g["field"] for g in groups] == ["生日", "所在城市"]
    city = next(g for g in groups if g["field"] == "所在城市")
    assert city["count"] == 2
    assert [c["value"] for c in city["candidates"]] == ["南京", "样例城市甲"]


def test_bulk_accept_and_reject(tmp_data):
    db.init_db()
    cid = _contact()
    a = _fact(cid, "所在城市", "样例城市甲", 0.9)
    b = _fact(cid, "所在城市", "南京", 0.5)
    c = _fact(cid, "生日", "3月26日", 0.6)
    client = TestClient(app)
    assert client.post("/api/facts/bulk", json={"ids": [a], "action": "accept"}).json()["updated"] == 1
    assert client.post("/api/facts/bulk", json={"ids": [b, c], "action": "reject"}).json()["updated"] == 2
    with db.connect() as conn:
        rows = {row["id"]: row["status"] for row in rf.list_facts(conn, cid, status=None)}
    assert rows[a] == "active"
    assert rows[b] == "rejected"
    assert rows[c] == "rejected"
    assert client.get(f"/api/contacts/{cid}/pending").json()["groups"] == []


def test_bulk_rejects_invalid_action(tmp_data):
    db.init_db()
    cid = _contact()
    fid = _fact(cid, "生日", "3月26日", 0.6)
    resp = TestClient(app).post("/api/facts/bulk", json={"ids": [fid], "action": "delete"})
    assert resp.status_code == 400


def test_patch_value_and_status(tmp_data):
    db.init_db()
    cid = _contact()
    fid = _fact(cid, "职业", "实习生", 0.9, status="active")
    client = TestClient(app)
    assert client.patch(f"/api/facts/{fid}", json={"value": "产品经理"}).json()["ok"] is True
    with db.connect() as conn:
        row = next(r for r in rf.list_facts(conn, cid) if r["id"] == fid)
    assert row["value"] == "产品经理"
    client.patch(f"/api/facts/{fid}", json={"status": "pending"})
    with db.connect() as conn:
        row = next(r for r in rf.list_facts(conn, cid) if r["id"] == fid)
    assert row["status"] == "pending"


def test_patch_rejects_empty_value(tmp_data):
    db.init_db()
    cid = _contact()
    fid = _fact(cid, "职业", "实习生", 0.9, status="active")
    assert TestClient(app).patch(f"/api/facts/{fid}", json={"value": "  "}).status_code == 400


def test_soft_delete_hides_from_profile(tmp_data):
    db.init_db()
    cid = _contact()
    fid = _fact(cid, "职业", "实习生", 0.9, status="active")
    client = TestClient(app)
    assert client.delete(f"/api/facts/{fid}").json()["ok"] is True
    body = client.get(f"/api/contacts/{cid}/profile").json()
    assert body["total"] == 0
    with db.connect() as conn:
        row = next(r for r in rf.list_facts(conn, cid) if r["id"] == fid)
    assert row["status"] == "deleted"
