from datetime import datetime, timedelta

import pytest

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import brief
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import messages as rm
from app.repo import sources as rs

# 固定锚点：测试数据与「被测代码运行期的 now」必须同源冻结，跨零点才不会偏移
TODAY = datetime(2026, 11, 28, 12, 0, 0)


def _patch_brief_clock(monkeypatch, fixed: datetime) -> None:
    """把 app.repo.brief 模块内绑定的 date/datetime 换掉，让生产代码读到冻结时间。

    只改测试文件自己的 datetime 导入是无效的：brief.py 用的是它自己
    `from datetime import date, datetime` 绑定的名字。
    """
    from app.repo import brief as _brief

    class _Date(_brief.date):  # 继承真实 date，保留 isoformat/算术能力
        @classmethod
        def today(cls):
            return fixed.date()

    class _DateTime(_brief.datetime):  # 继承真实 datetime，保留 fromisoformat
        @classmethod
        def now(cls, tz=None):
            return fixed

    monkeypatch.setattr(_brief, "date", _Date)
    monkeypatch.setattr(_brief, "datetime", _DateTime)


@pytest.fixture(autouse=True)
def _freeze_brief_clock(monkeypatch):
    _patch_brief_clock(monkeypatch, TODAY)


def _contact(name="简报对象"):
    with db.connect() as conn:
        return rc.create_contact(conn, name)


def _msgs(cid, stamps):
    with db.connect() as conn:
        sid = rs.create_source(conn, "chat", "b.csv")
        rm.insert_messages(conn, cid, sid, [(ts, "them", "内容") for ts in stamps])


def _fact(cid, field, value, days_ago=0, confidence=0.9):
    ts = (TODAY - timedelta(days=days_ago)).isoformat(timespec="seconds")
    with db.connect() as conn:
        rf.insert_fact(conn, cid, field, value, confidence, "原句", ts, "active")


def test_summary_counts_and_temperature(tmp_data):
    db.init_db()
    cid = _contact()
    _msgs(
        cid,
        [
            (TODAY - timedelta(days=800)).isoformat(timespec="seconds"),
            (TODAY - timedelta(days=2)).isoformat(timespec="seconds"),
        ],
    )
    with db.connect() as conn:
        data = brief.build(conn, cid)
    assert "2 条消息" in data["summary"]["line"]
    assert data["summary"]["tone"] == "recent"
    assert data["summary"]["days_since_last"] == 2
    assert data["summary"]["years"] >= 2


def test_moments_exclude_stable_facts_and_cap_three(tmp_data):
    db.init_db()
    cid = _contact()
    _msgs(cid, [TODAY.isoformat(timespec="seconds")])
    _fact(cid, "生日", "3月26日", days_ago=1)
    for i, field in enumerate(["正在忙的事", "近期计划", "职业", "生活状况"]):
        _fact(cid, field, f"值{i}", days_ago=i + 1)
    with db.connect() as conn:
        data = brief.build(conn, cid)
    texts = [m["text"] for m in data["moments"]]
    assert len(texts) == 3
    assert all("生日" not in text for text in texts)


def test_cautions_priority_order(tmp_data):
    db.init_db()
    cid = _contact()
    _fact(cid, "送礼线索", "想要台灯")
    _fact(cid, "过敏", "紫外线过敏")
    _fact(cid, "忌讳话题", "别提加班")
    _fact(cid, "饮食忌口", "不吃辣")
    with db.connect() as conn:
        data = brief.build(conn, cid)
    assert [c["field"] for c in data["cautions"]] == ["忌讳话题", "过敏", "饮食忌口"]


def test_brief_endpoint_shape(tmp_data):
    db.init_db()
    cid = _contact()
    _msgs(cid, [TODAY.isoformat(timespec="seconds")])
    body = TestClient(app).get(f"/api/contacts/{cid}/brief").json()
    assert {
        "summary",
        "moments",
        "cautions",
        "has_facts",
        "recent_talk",
        "relation",
        "max_age_days",
        "quality",
        "omitted_old_count",
        "empty_reason",
        "empty_text",
    } <= set(body)
    assert body["summary"]["messages"] == 1


def test_brief_missing_contact_404(tmp_data):
    db.init_db()
    assert TestClient(app).get("/api/contacts/9999/brief").status_code == 404


def test_summary_counts_deterministic_under_frozen_clock(tmp_data):
    """护栏：生产 brief 必须真的读到冻结时间，而不只是测试文件把 TODAY 改了常量。"""
    db.init_db()
    assert brief.date.today() == TODAY.date()
    assert brief.datetime.now() == TODAY

