"""画像聚合：当前事实的分组顺序、过期剔除、待确认候选的排序。

分组结果直接映射到详情页的模块卡片，字段顺序和过期计数错了，
用户看到的就是「同一职业有两条最新值」或「早就失效的近况还挂着」。
"""

from datetime import datetime, timedelta

import pytest

from app import db
from app.extract import fields as fmeta
from app.repo import contacts as rc
from app.repo import facts as rf


@pytest.fixture
def conn(tmp_data):
    db.init_db()
    connection = db.connect()
    yield connection
    connection.close()


@pytest.fixture
def cid(conn):
    return rc.create_contact(conn, "画像对象")


def _fact(conn, cid, field, value, observed_at, status="active", confidence=0.9):
    return rf.insert_fact(conn, cid, field, value, confidence, f"引文{value}", observed_at, status)


def test_insert_fact_sets_deadline_from_ttl(conn, cid):
    inserted = _fact(conn, cid, "健康状况", "感冒", "2024-03-01T10:00:00")
    row = conn.execute("select valid_until from facts where id = ?", (inserted,)).fetchone()
    assert row["valid_until"] == "2024-03-31T10:00:00"


def test_insert_fact_leaves_stable_field_without_deadline(conn, cid):
    inserted = _fact(conn, cid, "生日", "3月26日", "2024-03-01T10:00:00")
    assert conn.execute("select valid_until from facts where id = ?", (inserted,)).fetchone()[0] is None


def test_insert_fact_dedupes_within_thirty_days(conn, cid):
    first = _fact(conn, cid, "职业", "学生", "2024-03-01T10:00:00")
    duplicate = _fact(conn, cid, "职业", "学生", "2024-03-20T10:00:00")
    assert first is not None
    assert duplicate is None
    assert len(rf.list_facts(conn, cid)) == 1


def test_grouped_current_uses_latest_value_and_keeps_history(conn, cid):
    _fact(conn, cid, "职业", "学生", "2024-01-01T10:00:00")
    _fact(conn, cid, "职业", "工程师", "2024-06-01T10:00:00")

    body = rf.grouped_current(conn, cid)
    module = next(item for item in body["modules"] if item["module"] == "基本档案")
    career = next(field for field in module["fields"] if field["field"] == "职业")

    assert career["value"] == "工程师"
    assert career["history_count"] == 1
    assert [item["value"] for item in career["history"]] == ["学生"]
    assert career["volatility"] == "evolving"
    assert body["total"] == 2  # total 统计的是有效事实条数，不是字段数


def test_grouped_current_orders_modules_and_fields_by_dictionary(conn, cid):
    _fact(conn, cid, "职业", "学生", "2024-06-01T10:00:00")
    _fact(conn, cid, "家乡", "福建", "2024-06-01T10:00:00")
    _fact(conn, cid, "宠物", "猫", "2024-06-01T10:00:00")
    _fact(conn, cid, "兴趣爱好占位", "x", "2024-06-01T10:00:00")  # 未知字段 → 模块「其他」

    body = rf.grouped_current(conn, cid)
    modules = [item["module"] for item in body["modules"]]
    assert modules == ["基本档案", "家庭", "其他"]
    basic_fields = [field["field"] for field in body["modules"][0]["fields"]]
    assert basic_fields == ["家乡", "职业"]
    assert body["modules"][2]["fields"][0]["volatility"] == ""


def test_grouped_current_moves_expired_facts_into_expired_count(conn, cid):
    long_ago = (datetime.now() - timedelta(days=60)).isoformat(timespec="seconds")
    recent = datetime.now().isoformat(timespec="seconds")
    _fact(conn, cid, "健康状况", "感冒", long_ago)
    _fact(conn, cid, "健康状况", "已恢复", recent)

    body = rf.grouped_current(conn, cid)
    module = next(item for item in body["modules"] if item["module"] == "身体与习惯")
    health = module["fields"][0]

    assert health["value"] == "已恢复"
    assert health["expired_count"] == 1
    assert health["history_count"] == 0
    assert body["expired_total"] == 1


def test_grouped_current_hides_module_when_every_fact_expired(conn, cid):
    long_ago = (datetime.now() - timedelta(days=200)).isoformat(timespec="seconds")
    _fact(conn, cid, "送礼线索", "想要耳机", long_ago)

    body = rf.grouped_current(conn, cid)
    assert body["modules"] == []
    assert body["total"] == 0
    assert body["expired_total"] == 1


def test_grouped_current_limits_history_to_five_entries(conn, cid):
    base = datetime(2024, 1, 1, 10, 0, 0)
    for index in range(8):
        _fact(
            conn,
            cid,
            "感官偏好",
            f"偏好{index}",
            (base + timedelta(days=index)).isoformat(timespec="seconds"),
        )
    entry = rf.grouped_current(conn, cid)["modules"][0]["fields"][0]
    assert entry["value"] == "偏好7"
    assert entry["history_count"] == 7
    assert len(entry["history"]) == 5
    assert [item["value"] for item in entry["history"]] == [f"偏好{i}" for i in range(6, 1, -1)]


def test_grouped_current_ignores_pending_and_rejected(conn, cid):
    _fact(conn, cid, "职业", "学生", "2024-06-01T10:00:00", status="pending")
    _fact(conn, cid, "家乡", "福建", "2024-06-01T10:00:00", status="rejected")
    body = rf.grouped_current(conn, cid)
    assert (body["modules"], body["total"]) == ([], 0)


def test_grouped_current_legacy_field_lands_in_its_module(conn, cid):
    _fact(conn, cid, "爱好", "吉他", "2024-06-01T10:00:00")
    body = rf.grouped_current(conn, cid)
    assert body["modules"][0]["module"] == "喜好"
    assert body["modules"][0]["fields"][0]["field"] == "爱好"


def test_pending_groups_sorted_by_confidence_then_time(conn, cid):
    _fact(conn, cid, "职业", "低把握", "2024-06-03T10:00:00", status="pending", confidence=0.2)
    _fact(conn, cid, "职业", "高把握", "2024-06-02T10:00:00", status="pending", confidence=0.8)
    _fact(conn, cid, "职业", "高把握更早", "2024-06-01T10:00:00", status="pending", confidence=0.8)

    groups = rf.pending_groups(conn, cid)
    assert len(groups) == 1
    group = groups[0]
    assert group["count"] == 3
    assert [item["value"] for item in group["candidates"]] == ["高把握更早", "高把握", "低把握"]
    assert group["module"] == "基本档案"
    assert group["known"] is True
    assert set(group["candidates"][0]) == {"id", "value", "confidence", "quote", "observed_at"}


def test_pending_groups_orders_by_field_dictionary_and_marks_legacy(conn, cid):
    _fact(conn, cid, "职业", "学生", "2024-06-01T10:00:00", status="pending")
    _fact(conn, cid, "家乡", "福建", "2024-06-01T10:00:00", status="pending")
    _fact(conn, cid, "爱好", "吉他", "2024-06-01T10:00:00", status="pending")

    groups = rf.pending_groups(conn, cid)
    assert [group["field"] for group in groups] == ["家乡", "职业", "爱好"]
    legacy = groups[-1]
    assert legacy["known"] is False
    assert legacy["module"] == "喜好"


def test_pending_groups_skips_fields_without_pending_rows(conn, cid):
    _fact(conn, cid, "职业", "学生", "2024-06-01T10:00:00", status="active")
    assert rf.pending_groups(conn, cid) == []


def test_reject_unknown_fields_only_touches_pending_legacy_rows(conn, cid):
    _fact(conn, cid, "爱好", "吉他", "2024-06-01T10:00:00", status="pending")
    _fact(conn, cid, "其他备注", "备注", "2024-06-01T10:00:00", status="pending")
    _fact(conn, cid, "职业", "学生", "2024-06-01T10:00:00", status="pending")
    _fact(conn, cid, "爱好", "旧数据已是 active", "2024-06-01T10:00:00", status="active")

    rejected = rf.reject_unknown_fields(conn, cid)
    statuses = {row["value"]: row["status"] for row in rf.list_facts(conn, cid)}
    assert rejected == 2
    assert statuses["吉他"] == "rejected"
    assert statuses["备注"] == "rejected"
    assert statuses["学生"] == "pending"
    assert statuses["旧数据已是 active"] == "active"


def test_reject_unknown_fields_can_be_scoped_to_one_contact(conn, cid):
    other = rc.create_contact(conn, "另一个人")
    _fact(conn, cid, "爱好", "吉他", "2024-06-01T10:00:00", status="pending")
    _fact(conn, other, "爱好", "跑步", "2024-06-01T10:00:00", status="pending")

    assert rf.reject_unknown_fields(conn, cid) == 1
    assert rf.list_facts(conn, other)[0]["status"] == "pending"


def test_set_status_many_with_empty_ids_is_noop(conn):
    assert rf.set_status_many(conn, [], "accepted") == 0


def test_set_status_many_updates_only_given_ids(conn, cid):
    first = _fact(conn, cid, "职业", "学生", "2024-06-01T10:00:00", status="pending")
    second = _fact(conn, cid, "家乡", "福建", "2024-06-01T10:00:00", status="pending")
    assert rf.set_status_many(conn, [first], "active") == 1
    statuses = {row["id"]: row["status"] for row in rf.list_facts(conn, cid)}
    assert statuses == {first: "active", second: "pending"}


def test_update_fact_requires_at_least_one_field(conn, cid):
    fact_id = _fact(conn, cid, "职业", "学生", "2024-06-01T10:00:00")
    assert rf.update_fact(conn, fact_id) is False


def test_update_fact_changes_value_and_status(conn, cid):
    fact_id = _fact(conn, cid, "职业", "学生", "2024-06-01T10:00:00")
    assert rf.update_fact(conn, fact_id, value="工程师", status="active") is True
    row = rf.list_facts(conn, cid)[0]
    assert (row["value"], row["status"]) == ("工程师", "active")
    assert rf.update_fact(conn, 999, value="x") is False


@pytest.mark.parametrize("field", ["生日", "职业", "感官偏好"])
def test_fields_without_ttl_never_expire_in_grouped_current(conn, cid, field):
    _fact(conn, cid, field, "值", "2020-01-01T10:00:00")
    assert rf.grouped_current(conn, cid)["expired_total"] == 0
    assert fmeta.ttl_of(field) is None