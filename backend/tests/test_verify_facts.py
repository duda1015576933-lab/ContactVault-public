import json

from app.extract.pipeline import _verify_facts


class VerifyProvider:
    def __init__(self, payload: str):
        self.payload = payload
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        return self.payload


CHUNK = [
    {"id": 1, "ts": "2026-01-01T10:00:00", "sender": "me", "text": "你不是翻译嘛"},
    {"id": 2, "ts": "2026-01-01T10:00:01", "sender": "them", "text": "我是小明"},
    {"id": 3, "ts": "2026-01-01T10:00:02", "sender": "them", "text": "来lol"},
]

FACTS = [
    {
        "field": "称呼偏好",
        "value": "自称小明",
        "quote": "我是小明",
        "confidence": 0.9,
        "observed_at": "2026-01-01T10:00:01",
        "message_id": 2,
    },
    {
        "field": "活动偏好",
        "value": "玩英雄联盟",
        "quote": "来lol",
        "confidence": 0.9,
        "observed_at": "2026-01-01T10:00:02",
        "message_id": 3,
    },
]


def test_context_verifier_can_drop_risky_fact():
    provider = VerifyProvider(json.dumps({"keep": []}))
    kept = _verify_facts(provider, CHUNK, FACTS)
    assert provider.calls == 1
    assert [fact["field"] for fact in kept] == ["活动偏好"]


def test_context_verifier_can_keep_risky_fact():
    provider = VerifyProvider(json.dumps({"keep": [1]}))
    kept = _verify_facts(provider, CHUNK, FACTS)
    assert [fact["field"] for fact in kept] == ["称呼偏好", "活动偏好"]


def test_verifier_failure_keeps_original_facts():
    provider = VerifyProvider("不是 JSON")
    kept = _verify_facts(provider, CHUNK, FACTS)
    assert kept == FACTS