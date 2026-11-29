from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import contacts as rc


def test_guess_tier_flags_services():
    assert rc.guess_tier("顺丰速运") == "service"
    assert rc.guess_tier("打印专用") == "service"
    assert rc.guess_tier("文件传输助手") == "service"
    assert rc.guess_tier("chat_utf8") == "service"
    assert rc.guess_tier("wxid_abc123") == "service"
    assert rc.guess_tier("联系人02") == "unknown"


def test_new_contact_gets_tier(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "瑞幸首席幸运官")
        row = conn.execute("select tier, is_starred from contacts where id = ?", (cid,)).fetchone()
    assert row["tier"] == "service"
    assert row["is_starred"] == 0


def test_people_view_hides_services(tmp_data):
    db.init_db()
    with db.connect() as conn:
        rc.create_contact(conn, "联系人02")
        rc.create_contact(conn, "顺丰速运")
    client = TestClient(app)
    people = client.get("/api/contacts?view=people").json()
    services = client.get("/api/contacts?view=service").json()
    assert [c["primary_name"] for c in people["items"]] == ["联系人02"]
    assert [c["primary_name"] for c in services["items"]] == ["顺丰速运"]
    assert people["total"] == 1
    assert services["total"] == 1


def test_star_sets_flag_and_orders_first(tmp_data):
    db.init_db()
    with db.connect() as conn:
        a = rc.create_contact(conn, "普通人")
        b = rc.create_contact(conn, "要记的人")
    client = TestClient(app)
    body = client.patch(f"/api/contacts/{b}", json={"is_starred": 1}).json()
    assert body["is_starred"] == 1
    items = client.get("/api/contacts?view=people").json()["items"]
    assert items[0]["primary_name"] == "要记的人"
    starred = client.get("/api/contacts?view=starred").json()["items"]
    assert [c["id"] for c in starred] == [b]


def test_star_can_be_cleared(tmp_data):
    db.init_db()
    with db.connect() as conn:
        a = rc.create_contact(conn, "取消星标")
    client = TestClient(app)
    client.patch(f"/api/contacts/{a}", json={"is_starred": 1})
    body = client.patch(f"/api/contacts/{a}", json={"is_starred": 0}).json()
    assert body["is_starred"] == 0
    assert client.get("/api/contacts?view=starred").json()["total"] == 0


def test_pending_view_only_lists_contacts_with_pending_facts(tmp_data):
    from app.extract import fields as fmeta
    from app.repo import facts as rf

    db.init_db()
    with db.connect() as conn:
        a = rc.create_contact(conn, "有待确认")
        b = rc.create_contact(conn, "没有待确认")
        rf.insert_fact(
            conn, a, "爱好", "旧字段", 0.5, "原句", "2026-01-01T10:00:00", "pending"
        )
    items = TestClient(app).get("/api/contacts?view=pending").json()["items"]
    assert [c["id"] for c in items] == [a]
