from datetime import date, datetime, timedelta

import pytest

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import brief
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import messages as rm
from app.repo import sources as rs

# 固定锚点：测试数据与被测代码运行期的 now 必须同源冻结，跨零点才不会偏移
TODAY = datetime(2026, 11, 28, 12, 0, 0)


def _patch_brief_clock(monkeypatch, fixed: datetime) -> None:
    """替换 app.repo.brief 模块内绑定的 date/datetime，让生产代码读到冻结时间。"""
    from app.repo import brief as _brief

    class _Date(_brief.date):  # 继承真实 date，保留 isoformat/算术
        @classmethod
        def today(cls):
            return fixed.date()

    class _DateTime(_brief.datetime):  # 继承真实 datetime，保留 fromisoformat
        @classmethod
        def now(cls, tz=None):
            return fixed

    from app.repo import insight as _insight

    monkeypatch.setattr(_brief, "date", _Date)
    monkeypatch.setattr(_brief, "datetime", _DateTime)
    monkeypatch.setattr(_insight, "date", _Date)
    monkeypatch.setattr(_insight, "datetime", _DateTime)


@pytest.fixture(autouse=True)
def _freeze_brief_clock(monkeypatch):
    _patch_brief_clock(monkeypatch, TODAY)


def _contact(name="关系对象", relation=None, last_days=None):
    with db.connect() as conn:
        cid = rc.create_contact(conn, name)
        if relation:
            rc.set_relation(conn, cid, relation)
        if last_days is not None:
            sid = rs.create_source(conn, "chat", f"{name}.csv")
            rm.insert_messages(
                conn,
                cid,
                sid,
                [((TODAY - timedelta(days=last_days)).isoformat(timespec="seconds"), "them", "内容")],
            )
    return cid


def _fact(cid, field, value, days_ago, status="active", confidence=0.9, no_ttl=False):
    ts = (TODAY - timedelta(days=days_ago)).isoformat(timespec="seconds")
    with db.connect() as conn:
        fact_id = rf.insert_fact(conn, cid, field, value, confidence, "原句", ts, status)
        if no_ttl:
            conn.execute("update facts set valid_until = null where id = ?", (fact_id,))
            conn.commit()
        return fact_id


def _brief(cid):
    with db.connect() as conn:
        return brief.build(conn, cid)


def test_relation_patch_and_validation(tmp_data):
    db.init_db()
    cid = _contact("关系校验")
    client = TestClient(app)
    body = client.patch(f"/api/contacts/{cid}", json={"relation": "family"}).json()
    assert body["relation"] == "family"
    assert body["relation_source"] == "manual"
    assert client.patch(f"/api/contacts/{cid}", json={"relation": "partner"}).status_code == 400


def test_old_database_defaults_to_other(tmp_data):
    db.init_db()
    cid = _contact("老库对象")
    with db.connect() as conn:
        row = conn.execute("select relation, relation_source from contacts where id=?", (cid,)).fetchone()
    assert (row["relation"], row["relation_source"]) == ("other", "default")


def test_family_window_365_boundary(tmp_data):
    db.init_db()
    cid = _contact("家人边界", "family", last_days=10)
    _fact(cid, "健康状况", "膝盖疼", 365, no_ttl=True)
    _fact(cid, "近期计划", "一年前的事", 366, no_ttl=True)
    data = _brief(cid)
    assert data["max_age_days"] == 365
    assert [m["text"] for m in data["moments"]] == ["健康状况：膝盖疼"]
    assert data["omitted_old_count"] == 1


def test_friend_window_180_and_client_window_90(tmp_data):
    db.init_db()
    friend = _contact("朋友边界", "friend", last_days=5)
    _fact(friend, "近期计划", "换工作", 180, no_ttl=True)
    _fact(friend, "正在忙的事", "备考", 181, no_ttl=True)
    friend_brief = _brief(friend)
    assert friend_brief["max_age_days"] == 180
    assert [m["text"] for m in friend_brief["moments"]] == ["近期计划：换工作"]
    assert friend_brief["omitted_old_count"] == 1

    client = _contact("客户边界", "client", last_days=5)
    _fact(client, "公司", "样例科技公司", 90, no_ttl=True)
    _fact(client, "职位", "采购", 91, no_ttl=True)
    client_brief = _brief(client)
    assert client_brief["max_age_days"] == 90
    assert [m["text"] for m in client_brief["moments"]] == ["公司：样例科技公司"]
    assert client_brief["omitted_old_count"] == 1


def test_mami_old_facts_do_not_fill_moments(tmp_data):
    db.init_db()
    cid = _contact("联系人09", "family", last_days=10)
    _fact(cid, "所在城市", "样例城市", 554, no_ttl=True)
    _fact(cid, "职业", "考研学生", 707, no_ttl=True)
    _fact(cid, "职业", "厂里工作", 1451, no_ttl=True)
    data = _brief(cid)
    assert data["moments"] == []
    assert data["omitted_old_count"] == 3
    assert data["empty_reason"] == "no_recent_moments"
    assert data["empty_text"] == "最近一年没有新动态"
    assert data["quality"]["level"] == "stale"


def test_pending_and_expired_facts_are_not_moments(tmp_data):
    db.init_db()
    cid = _contact("过期对象", "friend", last_days=2)
    _fact(cid, "近期计划", "待定", 2, status="pending")
    fact_id = _fact(cid, "正在忙的事", "临时状态", 2)
    with db.connect() as conn:
        conn.execute(
            "update facts set valid_until=? where id=?",
            ((TODAY - timedelta(days=1)).isoformat(timespec="seconds"), fact_id),
        )
        conn.commit()
    data = _brief(cid)
    assert data["moments"] == []
    assert data["empty_reason"] == "no_facts"


def test_cautions_ignore_window_but_honor_ttl(tmp_data):
    db.init_db()
    cid = _contact("注意事项", "family", last_days=2)
    _fact(cid, "过敏", "花粉", 500)
    _fact(cid, "饮食忌口", "不吃辣", 500)
    data = _brief(cid)
    assert {c["field"]: c["value"] for c in data["cautions"]} == {
        "过敏": "花粉",
        "饮食忌口": "不吃辣",
    }


def test_quality_thresholds_by_relation(tmp_data):
    db.init_db()
    family = _contact("家人质量", "family", last_days=2)
    _fact(family, "健康状况", "还好", 400, no_ttl=True)
    assert _brief(family)["quality"]["level"] == "stale"

    friend = _contact("朋友质量", "friend", last_days=2)
    _fact(friend, "正在忙的事", "写论文", 100, no_ttl=True)
    assert _brief(friend)["quality"]["level"] == "recent"

    client = _contact("客户质量", "client", last_days=2)
    _fact(client, "公司", "某公司", 60, no_ttl=True)
    assert _brief(client)["quality"]["level"] == "recent"


def test_suggest_by_relation_and_window(tmp_data):
    db.init_db()
    client = TestClient(app)

    family = _contact("家人建议", "family", last_days=2)
    _fact(family, "健康状况", "膝盖疼", 20)
    family_items = client.get(f"/api/contacts/{family}/suggest").json()["items"]
    assert len(family_items) == 1
    assert "膝盖疼" in family_items[0]["text"]
    assert "健康状况" not in family_items[0]["text"]

    colleague = _contact("同事建议", "colleague", last_days=2)
    _fact(colleague, "职业", "市场维护", 20)
    colleague_items = client.get(f"/api/contacts/{colleague}/suggest").json()["items"]
    assert "市场维护" in colleague_items[0]["text"]

    client_obj = _contact("客户建议", "client", last_days=2)
    _fact(client_obj, "公司", "样例科技公司", 60, no_ttl=True)
    _fact(client_obj, "职位", "采购", 100, no_ttl=True)
    client_items = client.get(f"/api/contacts/{client_obj}/suggest").json()["items"]
    assert len(client_items) == 1
    assert "样例科技公司" in client_items[0]["text"]
    assert "采购" not in client_items[0]["text"]


def test_suggest_skips_pending_and_far_past(tmp_data):
    db.init_db()
    client = TestClient(app)
    cid = _contact("无建议对象", "friend", last_days=2)
    _fact(cid, "近期计划", "待定", 2, status="pending")
    _fact(cid, "正在忙的事", "去年的事", 181, no_ttl=True)
    body = client.get(f"/api/contacts/{cid}/suggest").json()
    assert body["items"] == []
    assert body["reason"] == "no_recent_context"


def test_relation_filter_on_contacts(tmp_data):
    db.init_db()
    family = _contact("筛选家人", "family")
    _contact("筛选朋友", "friend")
    items = TestClient(app).get("/api/contacts", params={"relation": "family"}).json()["items"]
    assert [item["id"] for item in items] == [family]


@pytest.mark.parametrize(
    "anchor",
    [datetime(2026, 11, 28, 23, 59, 59), datetime(2026, 11, 29, 0, 0, 1)],
    ids=["before-midnight", "after-midnight"],
)
def test_window_boundary_independent_of_wall_clock(tmp_data, monkeypatch, anchor):
    """跨零点回归：锚点在 23:59:59 与次日 00:00:01，365 天边界结果必须一致。"""
    db.init_db()
    _patch_brief_clock(monkeypatch, anchor)
    cid = _contact("跨零点边界", "family")
    with db.connect() as conn:
        sid = rs.create_source(conn, "chat", "跨零点.csv")
        rm.insert_messages(
            conn,
            cid,
            sid,
            [((anchor - timedelta(days=1)).isoformat(timespec="seconds"), "them", "内容")],
        )
        edge = rf.insert_fact(
            conn,
            cid,
            "健康状况",
            "边界内",
            0.9,
            "原句",
            (anchor - timedelta(days=365)).isoformat(timespec="seconds"),
            "active",
        )
        over = rf.insert_fact(
            conn,
            cid,
            "近期计划",
            "边界外",
            0.9,
            "原句",
            (anchor - timedelta(days=366)).isoformat(timespec="seconds"),
            "active",
        )
        conn.execute(
            "update facts set valid_until = null where id in (?, ?)", (edge, over)
        )
        conn.commit()

    data = _brief(cid)
    assert [m["text"] for m in data["moments"]] == ["健康状况：边界内"]
    assert data["omitted_old_count"] == 1