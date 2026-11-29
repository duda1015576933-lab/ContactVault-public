from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import insight
from app.repo import messages as rm
from app.repo import sources as rs
from app.extract import tasks as rtasks


def _cid(name: str = "洞察对象") -> int:
    with db.connect() as conn:
        return rc.create_contact(conn, name)


def _msgs(cid: int, stamps: list[str]) -> None:
    with db.connect() as conn:
        sid = rs.get_or_create_source(conn, "chat", "i.csv")
        rm.insert_messages(conn, cid, sid, [(ts, "them", "内容") for ts in stamps])


def _fact(cid: int, field: str, value: str, ts: str | None = None) -> int:
    ts = ts or datetime.now().isoformat(timespec="seconds")
    with db.connect() as conn:
        return rf.insert_fact(conn, cid, field, value, 0.9, "原句", ts, "active")


def test_coverage_counts_messages_after_latest_fact(tmp_data):
    db.init_db()
    cid = _cid()
    _fact(cid, "职业", "工程师", ts="2026-01-01T10:00:00")
    _msgs(cid, ["2026-01-02T10:00:00", "2026-02-01T10:00:00"])
    body = TestClient(app).get(f"/api/contacts/{cid}/coverage").json()
    assert body["total_messages"] == 2
    assert body["messages_since_fact"] == 2
    assert body["needs_extract"] is True
    assert body["suggested_limit"] == 2


def test_coverage_when_no_facts(tmp_data):
    db.init_db()
    cid = _cid()
    _msgs(cid, ["2026-01-01T10:00:00"])
    body = TestClient(app).get(f"/api/contacts/{cid}/coverage").json()
    assert body["latest_fact_at"] is None
    assert body["messages_since_fact"] == 1


def test_suggest_birthday_and_plan(tmp_data):
    db.init_db()
    cid = _cid()
    soon = date.today() + timedelta(days=5)
    _fact(cid, "生日", f"{soon.month}月{soon.day}日")
    _fact(cid, "近期计划", "准备换工作")
    items = TestClient(app).get(f"/api/contacts/{cid}/suggest").json()["items"]
    assert any(item["kind"] == "birthday" for item in items)
    assert any("换工作" in item["text"] for item in items)


def test_snooze_hides_quiet_contact(tmp_data):
    db.init_db()
    cid = _cid("要稍后")
    _msgs(cid, ["2024-01-01T10:00:00"])
    with db.connect() as conn:
        from app.repo import followups as f

        f.refresh_last_contact(conn, cid)
        assert [r["id"] for r in f.quiet_contacts(conn)] == [cid]
    TestClient(app).post(f"/api/contacts/{cid}/snooze", json={"days": 7})
    with db.connect() as conn:
        from app.repo import followups as f

        assert f.quiet_contacts(conn) == []


def test_star_bulk(tmp_data):
    db.init_db()
    a = _cid("甲")
    b = _cid("乙")
    body = TestClient(app).post("/api/contacts/star-bulk", json={"ids": [a, b], "starred": True}).json()
    assert body["count"] == 2
    starred = TestClient(app).get("/api/contacts?view=starred").json()["items"]
    assert {c["id"] for c in starred} == {a, b}


def test_second_start_returns_existing_task(tmp_data):
    db.init_db()
    cid = _cid()
    _msgs(cid, [datetime.now().isoformat(timespec="seconds")])
    first = rtasks.start(cid, None, 500, None, False, True, None)
    second = rtasks.start(cid, None, 500, None, False, True, None)
    assert second["duplicate"] is True
    assert second["id"] == first["id"]


def test_suggest_does_not_stuff_field_name(tmp_data):
    db.init_db()
    cid = _cid()
    _fact(cid, "所在城市", "样例城市甲", ts="2026-06-22T10:00:00")
    body = TestClient(app).get(f"/api/contacts/{cid}/suggest").json()
    assert body["items"] == []
    assert body["reason"] == "no_recent_context"
