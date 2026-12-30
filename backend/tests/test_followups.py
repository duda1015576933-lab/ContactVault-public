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


def test_quiet_contacts_weighted_order_and_important_filter(tmp_data):
    db.init_db()
    old_other = _contact("多年前陌生人")
    recent_other = _contact("半年没聊普通人")
    rel_friend = _contact("已设关系朋友")
    starred = _contact("星标客户")
    today_dt = date.today()
    with db.connect() as conn:
        conn.execute(
            "update contacts set last_contact_at = ? where id = ?",
            ((today_dt - timedelta(days=800)).isoformat() + "T10:00:00", old_other),
        )
        conn.execute(
            "update contacts set last_contact_at = ? where id = ?",
            ((today_dt - timedelta(days=180)).isoformat() + "T10:00:00", recent_other),
        )
        conn.execute(
            "update contacts set last_contact_at = ?, relation = 'friend' where id = ?",
            ((today_dt - timedelta(days=500)).isoformat() + "T10:00:00", rel_friend),
        )
        conn.execute(
            "update contacts set last_contact_at = ?, is_starred = 1, relation = 'client' where id = ?",
            ((today_dt - timedelta(days=120)).isoformat() + "T10:00:00", starred),
        )
        conn.commit()
    client = TestClient(app)
    all_quiet = client.get("/api/today").json()["quiet"]
    assert [item["id"] for item in all_quiet] == [starred, rel_friend, recent_other, old_other]

    imp = client.get("/api/today?important_only=1").json()
    assert [item["id"] for item in imp["quiet"]] == [starred, rel_friend]
    assert imp["quiet_total"] == 2


def test_apply_relation_default_cycles_only_fills_missing(tmp_data):
    db.init_db()
    fam = _contact("家人未设周期")
    cli = _contact("客户已有周期")
    fri = _contact("朋友未设周期")
    col = _contact("同事未设周期")
    oth = _contact("其他未设周期")
    ts = "2026-10-01T10:00:00"
    with db.connect() as conn:
        conn.execute("update contacts set relation='family', last_contact_at=? where id=?", (ts, fam))
        conn.execute(
            "update contacts set relation='client', follow_cycle_days=14, last_contact_at=? where id=?",
            (ts, cli),
        )
        conn.execute("update contacts set relation='friend', last_contact_at=? where id=?", (ts, fri))
        conn.execute("update contacts set relation='colleague', last_contact_at=? where id=?", (ts, col))
        conn.execute("update contacts set relation='other', last_contact_at=? where id=?", (ts, oth))
        conn.commit()
    client = TestClient(app)
    assert client.get("/api/today").json()["relation_cycle_candidates"] == 3
    res = client.post("/api/contacts/cycle-by-relation")
    assert res.status_code == 200
    assert res.json() == {"updated": 3}
    with db.connect() as conn:
        cycles = {
            r["id"]: (r["follow_cycle_days"], r["next_due_at"])
            for r in conn.execute("select id, follow_cycle_days, next_due_at from contacts")
        }
    assert cycles[fam][0] == 30 and cycles[fam][1] is not None
    assert cycles[cli][0] == 14
    assert cycles[fri][0] == 60
    assert cycles[col][0] == 90
    assert cycles[oth][0] is None