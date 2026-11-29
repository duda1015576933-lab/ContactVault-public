import json
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app import db
from app.extract import pipeline, tasks
from app.main import app
from app.repo import brief
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import followups as rfu
from app.repo import messages as rm
from app.repo import sources as rs


def _cid(name: str = "修复对象") -> int:
    with db.connect() as conn:
        return rc.create_contact(conn, name)


def _msg(cid: int, ts: str, sender: str, text: str) -> None:
    with db.connect() as conn:
        sid = rs.get_or_create_source(conn, "chat", "f.csv")
        rm.insert_messages(conn, cid, sid, [(ts, sender, text)])


def _fact(cid: int, field: str, value: str, ts: str | None = None, status: str = "active") -> int:
    ts = ts or datetime.now().isoformat(timespec="seconds")
    with db.connect() as conn:
        return rf.insert_fact(conn, cid, field, value, 0.9, "原句", ts, status)


# ---------- P1-03 生日 ----------
def test_birthday_formats_all_parse(tmp_data):
    db.init_db()
    soon = date.today() + timedelta(days=3)
    values = [
        f"{soon.year - 30}-{soon.month:02d}-{soon.day:02d}",
        f"{soon.month}月{soon.day}日",
        f"{soon.month}-{soon.day}",
        f"{soon.month}/{soon.day}",
    ]
    cids = []
    for value in values:
        cid = _cid(f"生日{value}")
        _fact(cid, "生日", value)
        cids.append(cid)
    with db.connect() as conn:
        hits = rfu.birthdays_soon(conn)
    assert {h["id"] for h in hits} == set(cids)


def test_birthday_invalid_dates_are_skipped(tmp_data):
    db.init_db()
    for value in ["2-30", "13-01", "农历三月廿六", ""]:
        cid = _cid(f"坏生日{value}")
        _fact(cid, "生日", value)
    with db.connect() as conn:
        assert rfu.birthdays_soon(conn) == []


# ---------- P1-02 耗时估算 ----------
def test_estimate_is_provider_aware(tmp_data):
    db.init_db()
    cid = _cid()
    with db.connect() as conn:
        sid = rs.get_or_create_source(conn, "chat", "e.csv")
        rows = [
            ((datetime(2024, 5, 1) + timedelta(minutes=i)).isoformat(timespec="seconds"), "them", "内容" * 60)
            for i in range(400)
        ]
        rm.insert_messages(conn, cid, sid, rows)
        local = pipeline.estimate(conn, cid, None, 500, provider_kind="ollama")
        cloud = pipeline.estimate(conn, cid, None, 500, provider_kind="cloud")
    assert local["chunks"] == cloud["chunks"] > 0
    assert local["est_seconds_min"] >= cloud["est_seconds_max"]
    assert local["cold_start"] is True
    assert cloud["est_tokens"] == int(cloud["chars"] * 0.95)


# ---------- P1-05 归档 ----------
def test_archive_hides_from_views_and_can_be_restored(tmp_data):
    db.init_db()
    cid = _cid("要归档的人")
    client = TestClient(app)
    assert client.patch(f"/api/contacts/{cid}", json={"archived": 1}).status_code == 200
    assert client.get("/api/contacts?view=people").json()["total"] == 0
    archived = client.get("/api/contacts?view=archived").json()["items"]
    assert [c["id"] for c in archived] == [cid]
    client.patch(f"/api/contacts/{cid}", json={"archived": 0})
    assert client.get("/api/contacts?view=people").json()["total"] == 1


# ---------- P1-06 简报时效 ----------
def test_moments_prefer_recent_and_carry_age(tmp_data):
    db.init_db()
    cid = _cid("时效对象")
    _msg(cid, datetime.now().isoformat(timespec="seconds"), "them", "最近聊了新工作")
    old = (datetime.now() - timedelta(days=800)).isoformat(timespec="seconds")
    _fact(cid, "职业", "旧职业", ts=old)
    _fact(cid, "所在城市", "样例城市甲", ts=datetime.now().isoformat(timespec="seconds"))
    with db.connect() as conn:
        data = brief.build(conn, cid)
    assert data["moments"][0]["text"].startswith("所在城市")
    assert data["moments"][0]["age_days"] == 0
    # 800 天前的职业超出默认 180 天窗口，只计入「更早的信息」
    assert len(data["moments"]) == 1
    assert data["omitted_old_count"] == 1


# ---------- P1-07 空关键词按字段浏览 ----------
def test_facts_browse_by_field_without_query(tmp_data):
    db.init_db()
    cid = _cid("浏览对象")
    _fact(cid, "家庭成员", "有弟弟")
    _fact(cid, "活动偏好", "羽毛球")
    client = TestClient(app)
    body = client.get("/api/search/facts?field=家庭成员").json()
    assert body["total"] == 1 and body["items"][0]["value"] == "有弟弟"
    assert client.get("/api/search/facts").status_code == 400


# ---------- P1-01 任务落库 ----------
def test_tasks_persist_and_interrupt(tmp_data):
    db.init_db()
    cid = _cid("任务落库")
    with db.connect() as conn:
        conn.execute(
            "insert into extract_tasks(id, contact_id, status) values ('t1', ?, 'running')", (cid,)
        )
        conn.commit()
    assert tasks.mark_interrupted() >= 1
    snapshot = tasks.get("t1")
    assert snapshot["status"] == "interrupted"


# ---------- P2-04 卡片计数 ----------
def test_contact_list_includes_counts(tmp_data):
    db.init_db()
    cid = _cid("计数对象")
    _msg(cid, "2026-01-01T10:00:00", "them", "最近一句话")
    _fact(cid, "职业", "工程师")
    body = TestClient(app).get("/api/contacts?view=people").json()
    item = next(c for c in body["items"] if c["id"] == cid)
    assert item["message_count"] == 1
    assert item["fact_count"] == 1
    assert item["last_text"] == "最近一句话"


# ---------- P2-09 手动接触不被覆盖 ----------
def test_manual_contact_survives_backfill(tmp_data):
    db.init_db()
    cid = _cid("手动优先")
    _msg(cid, "2026-05-01T10:00:00", "them", "新消息")
    client = TestClient(app)
    client.post(f"/api/contacts/{cid}/touch", json={"note": "线下见面"})
    with db.connect() as conn:
        before = conn.execute(
            "select last_contact_at, last_contact_source from contacts where id = ?", (cid,)
        ).fetchone()
        rfu.refresh_last_contact(conn)
        after = conn.execute(
            "select last_contact_at from contacts where id = ?", (cid,)
        ).fetchone()
    assert before["last_contact_source"] == "manual"
    assert after["last_contact_at"] == before["last_contact_at"]


# ---------- P2-10 久未聊上下文 ----------
def test_quiet_contacts_carry_last_text(tmp_data):
    db.init_db()
    cid = _cid("久未联系")
    _msg(cid, "2024-01-01T10:00:00", "them", "好久不见，最近在忙什么")
    with db.connect() as conn:
        rfu.refresh_last_contact(conn, cid)
        rows = rfu.quiet_contacts(conn)
    assert rows and rows[0]["id"] == cid
    assert "好久不见" in rows[0]["last_text"]


# ---------- P2-08 双方同句时取对方 ----------
def test_quote_prefers_their_message():
    chunk = [
        {"id": 1, "ts": "2026-01-01T10:00:00", "sender": "me", "text": "那明天见吧"},
        {"id": 2, "ts": "2026-01-01T10:05:00", "sender": "them", "text": "那明天见吧，我先睡了"},
    ]
    items = [{"field": "近期计划", "value": "明天见", "quote": "那明天见吧", "confidence": 0.9}]
    valid = pipeline._validate(items, chunk)
    assert len(valid) == 1
    assert valid[0]["message_id"] == 2


def test_short_quote_is_rejected():
    chunk = [{"id": 1, "ts": "2026-01-01T10:00:00", "sender": "them", "text": "嗯"}]
    items = [{"field": "近期计划", "value": "嗯", "quote": "嗯", "confidence": 0.9}]
    assert pipeline._validate(items, chunk) == []
