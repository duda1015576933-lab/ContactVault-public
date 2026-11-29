import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db
from app.api import extract as extract_api
from app.main import app
from app.repo import contacts as rc
from app.repo import messages as rm
from app.repo import sources as rs


class FakeProvider:
    name = "fake"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        reply = self.replies.pop(0) if self.replies else []
        return json.dumps(reply, ensure_ascii=False)


@pytest.fixture(autouse=True)
def _reset_provider():
    yield
    extract_api.set_provider(None)


def _seed(texts):
    with db.connect() as conn:
        cid = rc.create_contact(conn, "抽取对象")
        sid = rs.create_source(conn, "chat", "x.csv")
        rm.insert_messages(
            conn,
            cid,
            sid,
            [((datetime(2024, 3, 1, 10, 0) + timedelta(minutes=i)).isoformat(timespec="seconds"), "them", t) for i, t in enumerate(texts)],
        )
    return cid


def test_only_quoted_facts_are_kept(tmp_data):
    db.init_db()
    cid = _seed(["我最近在学吉他，周末还去爬山"])
    extract_api.set_provider(
        FakeProvider(
            [
                [
                    {"field": "活动偏好", "value": "吉他", "quote": "我最近在学吉他", "confidence": 0.9},
                    {"field": "活动偏好", "value": "游泳", "quote": "原文里没有这句", "confidence": 0.9},
                ]
            ]
        )
    )
    body = TestClient(app).post(f"/api/extract/contacts/{cid}").json()
    assert body["inserted"] == 1
    facts = TestClient(app).get(f"/api/contacts/{cid}/facts", params={"status": "active"}).json()
    assert [f["value"] for f in facts["items"]] == ["吉他"]
    assert facts["items"][0]["quote"] == "我最近在学吉他"


def test_low_confidence_goes_pending_and_can_be_accepted(tmp_data):
    db.init_db()
    cid = _seed(["可能在做装修吧"])
    extract_api.set_provider(
        FakeProvider(
            [[{"field": "正在忙的事", "value": "装修", "quote": "可能在做装修吧", "confidence": 0.4}]]
        )
    )
    TestClient(app).post(f"/api/extract/contacts/{cid}")
    pending = TestClient(app).get(
        f"/api/contacts/{cid}/facts", params={"status": "pending"}
    ).json()["items"]
    assert len(pending) == 1
    assert TestClient(app).post(f"/api/facts/{pending[0]['id']}/accept").status_code == 200
    active = TestClient(app).get(
        f"/api/contacts/{cid}/facts", params={"status": "active"}
    ).json()["items"]
    assert [f["value"] for f in active] == ["装修"]


def test_reject_hides_fact(tmp_data):
    db.init_db()
    cid = _seed(["我养了两只猫"])
    extract_api.set_provider(
        FakeProvider([[{"field": "宠物", "value": "猫", "quote": "我养了两只猫", "confidence": 0.9}]])
    )
    TestClient(app).post(f"/api/extract/contacts/{cid}")
    fact = TestClient(app).get(f"/api/contacts/{cid}/facts").json()["items"][0]
    TestClient(app).post(f"/api/facts/{fact['id']}/reject")
    active = TestClient(app).get(
        f"/api/contacts/{cid}/facts", params={"status": "active"}
    ).json()["items"]
    assert active == []


def test_long_history_is_chunked(tmp_data):
    db.init_db()
    cid = _seed([f"第{i}条消息，今天天气不错" for i in range(500)])
    provider = FakeProvider([[{"field": "其他备注", "value": "天气", "quote": "今天天气不错", "confidence": 0.9}]] * 5)
    extract_api.set_provider(provider)
    body = TestClient(app).post(f"/api/extract/contacts/{cid}").json()
    assert body["chunks"] >= 3
    assert provider.calls == body["chunks"]


def test_duplicate_fact_is_dropped(tmp_data):
    db.init_db()
    cid = _seed(["我最近在学吉他"])
    reply = [{"field": "活动偏好", "value": "吉他", "quote": "我最近在学吉他", "confidence": 0.9}]
    extract_api.set_provider(FakeProvider([reply, reply]))
    TestClient(app).post(f"/api/extract/contacts/{cid}", json={"full": True})
    body = TestClient(app).post(f"/api/extract/contacts/{cid}", json={"full": True}).json()
    assert body["inserted"] == 0
    assert body["dropped"] >= 1

RECENT_OLD = (datetime.now() - timedelta(days=60)).isoformat(timespec="seconds")
RECENT_NEW = (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds")


def _seed_mixed(rows):
    with db.connect() as conn:
        cid = rc.create_contact(conn, "混合对象")
        sid = rs.create_source(conn, "chat", "m.csv")
        rm.insert_messages(conn, cid, sid, rows)
    return cid


def test_facts_from_my_own_messages_are_dropped(tmp_data):
    db.init_db()
    cid = _seed_mixed(
        [
            ("2024-05-01T10:00:00", "them", "我在学吉他"),
            ("2024-05-01T10:05:00", "me", "我最近在学游泳"),
        ]
    )
    extract_api.set_provider(
        FakeProvider(
            [
                [
                    {"field": "活动偏好", "value": "游泳", "quote": "我最近在学游泳", "confidence": 0.9},
                    {"field": "活动偏好", "value": "吉他", "quote": "我在学吉他", "confidence": 0.9},
                ]
            ]
        )
    )
    body = TestClient(app).post(f"/api/extract/contacts/{cid}").json()
    assert body["inserted"] == 1
    facts = TestClient(app).get(f"/api/contacts/{cid}/facts").json()["items"]
    assert [f["value"] for f in facts] == ["吉他"]


def test_observed_at_uses_quote_message_time(tmp_data):
    db.init_db()
    cid = _seed_mixed(
        [
            (RECENT_OLD, "them", "我在杭州上班"),
            (RECENT_NEW, "them", "今天下班好晚"),
        ]
    )
    extract_api.set_provider(
        FakeProvider(
            [[{"field": "所在城市", "value": "杭州", "quote": "我在杭州上班", "confidence": 0.9}]]
        )
    )
    TestClient(app).post(f"/api/extract/contacts/{cid}")
    facts = TestClient(app).get(f"/api/contacts/{cid}/facts").json()["items"]
    assert facts[0]["observed_at"] == RECENT_OLD
