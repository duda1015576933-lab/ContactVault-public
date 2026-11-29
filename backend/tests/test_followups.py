from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import contacts as rc
from app.repo import followups as rf


def _contact(name):
    with db.connect() as conn:
        return rc.create_contact(conn, name)


def test_changing_cycle_recomputes_next_due(tmp_data):
    db.init_db()
    cid = _contact("周期调整")
    client = TestClient(app)
    client.post(f"/api/contacts/{cid}/touch", json={"note": ""})
    client.patch(f"/api/contacts/{cid}", json={"follow_cycle_days": 10})
    with db.connect() as conn:
        row = conn.execute(
            "select last_contact_at, next_due_at from contacts where id = ?", (cid,)
        ).fetchone()
    expected = (datetime.fromisoformat(row["last_contact_at"]) + timedelta(days=10)).isoformat(
        timespec="seconds"
    )
    assert row["next_due_at"] == expected


def test_cycle_and_touch_recompute_next_due(tmp_data):
    db.init_db()
    cid = _contact("钱九")
    client = TestClient(app)
    client.patch(f"/api/contacts/{cid}", json={"follow_cycle_days": 30})
    body = client.post(
        f"/api/contacts/{cid}/touch", json={"channel": "微信", "note": "聊了换工作"}
    ).json()
    assert body["last_contact_at"].startswith(date.today().isoformat())
    assert body["next_due_at"][:10] > date.today().isoformat()
    with db.connect() as conn:
        row = conn.execute("select follow_cycle_days from contacts where id = ?", (cid,)).fetchone()
    assert row["follow_cycle_days"] == 30


def test_due_buckets(tmp_data):
    db.init_db()
    overdue = _contact("逾期的人")
    fresh = _contact("刚聊过的人")
    stale = _contact("很久没聊的人")
    client = TestClient(app)
    client.post(f"/api/contacts/{overdue}/touch", json={"note": ""})
    client.post(f"/api/contacts/{fresh}/touch", json={"note": ""})
    with db.connect() as conn:
        conn.execute(
            "update contacts set last_contact_at = '2024-01-01T10:00:00',"
            " next_due_at = '2024-01-31T10:00:00' where id = ?",
            (overdue,),
        )
        conn.execute(
            "update contacts set last_contact_at = '2024-01-01T10:00:00',"
            " next_due_at = '2099-01-31T10:00:00' where id = ?",
            (stale,),
        )
        conn.execute(
            "update contacts set next_due_at = ? where id = ?",
            ((date.today() + timedelta(days=2)).isoformat() + "T10:00:00", fresh),
        )
        conn.commit()
    body = client.get("/api/today").json()
    assert overdue in [c["id"] for c in body["overdue"]]
    assert fresh in [c["id"] for c in body["due_soon"]]


def test_contact_without_history_is_not_counted_as_overdue(tmp_data):
    db.init_db()
    cid = _contact("新人")
    body = TestClient(app).get("/api/today").json()
    assert cid not in [c["id"] for c in body["overdue"]]


def test_touch_creates_timeline_event(tmp_data):
    db.init_db()
    cid = _contact("记录验证")
    TestClient(app).post(f"/api/contacts/{cid}/touch", json={"channel": "见面", "note": "聊到养猫"})
    with db.connect() as conn:
        rows = conn.execute(
            "select kind, detail from timeline_events where contact_id = ?", (cid,)
        ).fetchall()
    assert [r["kind"] for r in rows] == ["followup"]
    assert "养猫" in rows[0]["detail"]


def test_touch_missing_contact_returns_404(tmp_data):
    db.init_db()
    assert TestClient(app).post("/api/contacts/999/touch", json={"note": ""}).status_code == 404