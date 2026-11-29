from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db
from app.extract import fields as fmeta
from app.main import app
from app.repo import contacts as rc
from app.repo import facts as rf


def _contact() -> int:
    with db.connect() as conn:
        return rc.create_contact(conn, "画像对象")


def _add(contact_id: int, field: str, value: str, days_ago: int = 0, conf: float = 0.9):
    ts = (datetime.now() - timedelta(days=days_ago)).isoformat(timespec="seconds")
    with db.connect() as conn:
        return rf.insert_fact(
            conn, contact_id, field, value, conf, "原句", ts, "active"
        )


def test_field_defs_are_consistent():
    assert fmeta.FIELDS == [name for name, *_ in fmeta.FIELD_DEFS]
    assert len(set(fmeta.FIELDS)) == len(fmeta.FIELDS)
    for name, module, vol, ttl, _hint in fmeta.FIELD_DEFS:
        assert module in fmeta.MODULE_ORDER
        assert vol in ("stable", "evolving", "ephemeral")
        if vol == "ephemeral":
            assert ttl and ttl > 0
        if vol == "stable":
            assert ttl is None


def test_taste_module_has_seven_fields():
    taste = [name for name, module, *_ in fmeta.FIELD_DEFS if module == "喜好"]
    assert taste == [
        "感官偏好",
        "审美偏好",
        "物质偏好",
        "社交偏好",
        "知识偏好",
        "活动偏好",
        "价值偏好",
    ]


def test_ephemeral_fact_gets_deadline_and_expires(tmp_data):
    db.init_db()
    cid = _contact()
    _add(cid, "健康状况", "感冒发烧", days_ago=45)
    _add(cid, "生日", "3月26日")
    with db.connect() as conn:
        rows = {row["field"]: row for row in rf.list_facts(conn, cid)}
        assert rows["健康状况"]["valid_until"] is not None
        assert rows["生日"]["valid_until"] is None
        profile = rf.grouped_current(conn, cid)

    fields = [f["field"] for m in profile["modules"] for f in m["fields"]]
    assert "健康状况" not in fields
    assert "生日" in fields
    assert profile["expired_total"] == 1


def test_latest_wins_and_history_counted(tmp_data):
    db.init_db()
    cid = _contact()
    _add(cid, "所在城市", "样例城市乙", days_ago=400)
    _add(cid, "所在城市", "样例城市甲", days_ago=10)
    _add(cid, "所在城市", "样例城市丙", days_ago=200)
    with db.connect() as conn:
        profile = rf.grouped_current(conn, cid)

    basic = next(m for m in profile["modules"] if m["module"] == "基本档案")
    city = next(f for f in basic["fields"] if f["field"] == "所在城市")
    assert city["value"] == "样例城市甲"
    assert city["history_count"] == 2
    assert city["volatility"] == "evolving"


def test_modules_are_ordered_and_empty_modules_skipped(tmp_data):
    db.init_db()
    cid = _contact()
    _add(cid, "价值偏好", "不想结婚生子")
    _add(cid, "生日", "3月26日")
    with db.connect() as conn:
        profile = rf.grouped_current(conn, cid)
    names = [m["module"] for m in profile["modules"]]
    assert names == ["基本档案", "喜好"]


def test_profile_endpoint(tmp_data):
    db.init_db()
    cid = _contact()
    _add(cid, "活动偏好", "玩英雄联盟")
    body = TestClient(app).get(f"/api/contacts/{cid}/profile").json()
    assert body["total"] == 1
    assert body["modules"][0]["fields"][0]["field"] == "活动偏好"


def test_legacy_fields_map_to_modules(tmp_data):
    db.init_db()
    cid = _contact()
    _add(cid, "其他备注", "有车")
    _add(cid, "爱好", "玩炉石传说")
    with db.connect() as conn:
        profile = rf.grouped_current(conn, cid)
    modules = {m["module"]: [f["field"] for f in m["fields"]] for m in profile["modules"]}
    assert modules["生活状况"] == ["其他备注"]
    assert modules["喜好"] == ["爱好"]