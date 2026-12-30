"""手动添加画像要点（POST /api/contacts/{id}/facts）测试。"""

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import contacts as rc

client = TestClient(app)


def test_create_manual_fact_happy_and_validation(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "测试人")

    assert client.post("/api/contacts/9999/facts", json={"field": "职业", "value": "医生"}).status_code == 404
    assert client.post(f"/api/contacts/{cid}/facts", json={"field": "不存在字段", "value": "x"}).status_code == 400
    assert client.post(f"/api/contacts/{cid}/facts", json={"field": "职业", "value": "  "}).status_code == 400
    assert (
        client.post(
            f"/api/contacts/{cid}/facts",
            json={"field": "职业", "value": "医生", "observed_at": "bad-date"},
        ).status_code
        == 400
    )

    res = client.post(
        f"/api/contacts/{cid}/facts",
        json={"field": "过敏", "value": "花生过敏", "quote": "上次聚餐亲口说的"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "active"
    assert body["duplicate"] is False

    profile = client.get(f"/api/contacts/{cid}/profile").json()
    flat = [f for m in profile["modules"] for f in m["fields"]]
    assert len(flat) == 1
    assert flat[0]["field"] == "过敏"
    assert flat[0]["value"] == "花生过敏"
    assert flat[0]["source_type"] == "manual"
    assert flat[0]["quote"] == "上次聚餐亲口说的"

    # 30 天内归一化重复提交，不应产生重复行
    dup = client.post(
        f"/api/contacts/{cid}/facts",
        json={"field": "过敏", "value": "花生过敏。"},
    )
    assert dup.status_code == 200
    assert dup.json()["id"] == body["id"]
    assert dup.json()["duplicate"] is True


def test_create_manual_fact_promotes_existing_pending(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "待确认转正")
        from app.repo import facts as rf

        pending_id = rf.insert_fact(
            conn,
            cid,
            "所在城市",
            "目前在杭州",
            confidence=0.8,
            quote="",
            observed_at="2026-12-25T10:00:00",
            status="pending",
            source_id=None,
            source_type="chat",
        )
        assert pending_id is not None

    res = client.post(
        f"/api/contacts/{cid}/facts",
        json={
            "field": "所在城市",
            "value": "杭州",
            "quote": "当面确认",
            "observed_at": "2026-12-28T10:00:00",
        },
    )
    assert res.status_code == 200
    assert res.json() == {"id": pending_id, "status": "active", "duplicate": True}
    with db.connect() as conn:
        row = conn.execute("select status, quote from facts where id = ?", (pending_id,)).fetchone()
    assert row["status"] == "active"
    assert row["quote"] == "当面确认"
