from fastapi.testclient import TestClient

from app import db
from app.main import app


def test_seed_is_idempotent_and_populates(tmp_data):
    db.init_db()
    client = TestClient(app)
    first = client.post("/api/demo/seed").json()
    assert first["created"] is True
    second = client.post("/api/demo/seed").json()
    assert second["created"] is False
    assert second["contact_id"] == first["contact_id"]

    cid = first["contact_id"]
    profile = client.get(f"/api/contacts/{cid}/profile").json()
    fields = [f["field"] for m in profile["modules"] for f in m["fields"]]
    assert "家乡" in fields and "饮食忌口" in fields and "宠物" in fields
    brief = client.get(f"/api/contacts/{cid}/brief").json()
    assert brief["summary"]["messages"] == 24
    assert brief["cautions"]
    assert brief["recent_talk"]


def test_demo_hidden_from_people_by_default(tmp_data):
    db.init_db()
    client = TestClient(app)
    cid = client.post("/api/demo/seed").json()["contact_id"]
    people = client.get("/api/contacts?view=people").json()["items"]
    assert all(item["id"] != cid for item in people)
    with_demo = client.get("/api/contacts?view=people&include_demo=1").json()["items"]
    assert any(item["id"] == cid for item in with_demo)


def test_remove_seed(tmp_data):
    db.init_db()
    client = TestClient(app)
    client.post("/api/demo/seed")
    assert client.delete("/api/demo/seed").json()["deleted"] is True
    assert client.delete("/api/demo/seed").json()["deleted"] is False
    assert client.get("/api/contacts?view=people&include_demo=1").json()["total"] == 0
