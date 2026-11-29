"""开场白建议的关系分支与生日边界。

建议只允许 0–2 句，且必须落在关系窗口内的新鲜事实上；
关系不同，可用的字段也不同（家人看健康/家庭，同事看职业，客户看公司）。
"""

from datetime import date, datetime, timedelta

import pytest

from app import db
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import insight


@pytest.fixture
def conn(tmp_data):
    db.init_db()
    connection = db.connect()
    yield connection
    connection.close()


def _contact(conn, relation=None):
    cid = rc.create_contact(conn, "建议对象")
    if relation:
        rc.set_relation(conn, cid, relation)
    return cid


def _fact(conn, cid, field, value, observed=None, status="active"):
    observed = observed or datetime.now().isoformat(timespec="seconds")
    return rf.insert_fact(conn, cid, field, value, 0.9, "原句", observed, status)


def _kinds(items):
    return [item["kind"] for item in items]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("自称感冒", "感冒"),
        ("被叫老王", "老王"),
        ("有弟弟", "弟弟"),
        ("是学生", "学生"),
        ("  普通值，。  ", "普通值"),
        ("", ""),
    ],
)
def test_phrase_strips_known_prefixes_and_punctuation(raw, expected):
    assert insight._phrase(raw) == expected


def test_family_uses_health_and_member(conn):
    cid = _contact(conn, "family")
    _fact(conn, cid, "健康状况", "自称感冒")
    _fact(conn, cid, "家庭成员", "有弟弟")

    items = insight.suggest(conn, cid)
    assert len(items) == 2
    assert "上次提到感冒，现在好些了吗？" in items[0]["text"]
    assert "弟弟最近怎么样？" in items[1]["text"]
    assert [item["kind"] for item in items] == ["health", "family"]


def test_family_without_facts_falls_back_after_long_silence(conn):
    cid = _contact(conn, "family")
    old = (datetime.now() - timedelta(days=120)).isoformat(timespec="seconds")
    with conn:
        conn.execute("update contacts set last_contact_at = ? where id = ?", (old, cid))

    items = insight.suggest(conn, cid)
    assert items == [
        {"text": "很久没聊，可以问一句家里最近怎么样。", "kind": "family", "source_fact": None}
    ]


def test_family_recent_contact_has_no_fallback(conn):
    cid = _contact(conn, "family")
    recent = (datetime.now() - timedelta(days=10)).isoformat(timespec="seconds")
    with conn:
        conn.execute("update contacts set last_contact_at = ? where id = ?", (recent, cid))
    assert insight.suggest(conn, cid) == []


def test_friend_uses_plan_busy_and_activity_but_caps_at_two(conn):
    cid = _contact(conn, "friend")
    _fact(conn, cid, "近期计划", "准备去重庆")
    _fact(conn, cid, "正在忙的事", "准备科目三")
    _fact(conn, cid, "活动偏好", "学吉他")

    items = insight.suggest(conn, cid)
    assert len(items) == 2
    assert "你上次说准备去重庆，后来去了吗？" == items[0]["text"]
    assert "最近准备科目三还顺利吗？" == items[1]["text"]
    assert _kinds(items) == ["plan", "busy"]


def test_colleague_falls_back_from_career_to_position(conn):
    cid = _contact(conn, "colleague")
    _fact(conn, cid, "职位", "后台开发")
    items = insight.suggest(conn, cid)
    assert items[0]["kind"] == "work"
    assert items[0]["text"] == "上次提到后台开发，最近进展怎么样？"


def test_client_prefers_company_then_plan(conn):
    cid = _contact(conn, "client")
    _fact(conn, cid, "公司", "某某科技")
    _fact(conn, cid, "近期计划", "签合同")
    items = insight.suggest(conn, cid)
    assert items[0]["text"] == "某某科技那边最近怎么样？"
    assert items[1]["text"] == "上次提到签合同，现在推进到哪一步了？"


def test_other_relation_uses_plan_and_busy(conn):
    cid = _contact(conn)
    _fact(conn, cid, "近期计划", "换工作")
    _fact(conn, cid, "正在忙的事", "搬家")
    items = insight.suggest(conn, cid)
    assert items[0]["text"] == "你上次说换工作，后来顺利吗？"
    assert items[1]["text"] == "最近搬家还顺利吗？"


def test_birthday_today_gets_a_dedicated_line(conn):
    cid = _contact(conn, "friend")
    today = date.today()
    _fact(conn, cid, "生日", f"{today.month}月{today.day}日")
    items = insight.suggest(conn, cid)
    assert items[0]["kind"] == "birthday"
    assert items[0]["text"] == "今天是生日，直接说句生日快乐最稳。"


def test_birthday_within_week_reports_days(conn):
    cid = _contact(conn, "friend")
    soon = date.today() + timedelta(days=3)
    _fact(conn, cid, "生日", f"{soon.month}月{soon.day}日")
    items = insight.suggest(conn, cid)
    assert items[0]["text"] == "3 天后是生日，可以提前问候一句。"


def test_birthday_far_away_is_ignored(conn):
    cid = _contact(conn, "friend")
    far = date.today() + timedelta(days=100)
    _fact(conn, cid, "生日", f"{far.month}月{far.day}日")
    assert insight.suggest(conn, cid) == []


@pytest.mark.parametrize("value", ["明年再说", "2月30日", ""])
def test_unparseable_or_impossible_birthday_is_skipped(conn, value):
    cid = _contact(conn, "friend")
    _fact(conn, cid, "生日", value)
    assert insight.suggest(conn, cid) == []


def test_birthday_already_passed_rolls_to_next_year(conn):
    cid = _contact(conn, "friend")
    yesterday = date.today() - timedelta(days=2)
    _fact(conn, cid, "生日", f"{yesterday.month}月{yesterday.day}日")
    # 已过生日 → 下次在明年，远超 7 天，不产生建议
    assert insight.suggest(conn, cid) == []


def test_expired_ephemeral_fact_is_not_used(conn):
    cid = _contact(conn, "family")
    _fact(conn, cid, "健康状况", "感冒", observed="2024-01-01T10:00:00")
    items = insight.suggest(conn, cid)
    assert items == []


def test_stale_fact_outside_relation_window_is_not_used(conn):
    cid = _contact(conn, "friend")
    old = (datetime.now() - timedelta(days=900)).isoformat(timespec="seconds")
    _fact(conn, cid, "近期计划", "换工作", observed=old)
    assert insight.suggest(conn, cid) == []


def test_pending_fact_is_never_suggested(conn):
    cid = _contact(conn, "friend")
    _fact(conn, cid, "近期计划", "换工作", status="pending")
    assert insight.suggest(conn, cid) == []


def test_missing_contact_row_falls_back_to_default_relation(conn):
    assert insight.suggest(conn, 999) == []


def test_coverage_on_contact_without_messages(conn):
    cid = _contact(conn)
    body = insight.coverage(conn, cid)
    assert body == {
        "latest_fact_at": None,
        "latest_fact_days_ago": None,
        "newest_message_at": None,
        "total_messages": 0,
        "messages_since_fact": 0,
        "needs_extract": False,
        "suggested_limit": 0,
    }


def test_coverage_uses_only_messages_after_latest_active_fact(conn):
    cid = _contact(conn)
    _fact(conn, cid, "职业", "工程师", observed="2026-01-01T10:00:00")
    from app.repo import messages as rm
    from app.repo import sources as rs

    sid = rs.create_source(conn, "chat", "cov.csv")
    rm.insert_messages(
        conn,
        cid,
        sid,
        [
            ("2025-12-01T10:00:00", "them", "旧消息"),
            ("2026-02-01T10:00:00", "them", "新消息一"),
            ("2026-03-01T10:00:00", "them", "新消息二"),
        ],
    )
    body = insight.coverage(conn, cid)
    assert body["total_messages"] == 3
    assert body["messages_since_fact"] == 2
    assert body["latest_fact_at"] == "2026-01-01T10:00:00"
    assert body["needs_extract"] is True
    assert body["suggested_limit"] == 2
    assert body["latest_fact_days_ago"] is not None