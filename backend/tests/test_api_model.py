import json

import pytest
from fastapi.testclient import TestClient

from app import db
from app.extract import factory
from app.extract.provider import CloudProvider, ExtractionError
from app.main import app
from app.repo import settings as rs


def _client():
    return TestClient(app)


def test_defaults_are_local_without_key(tmp_data):
    db.init_db()
    body = _client().get("/api/settings/model").json()
    assert body["kind"] == "ollama"
    assert body["has_key"] is False
    assert body["ollama_model"] == factory.DEFAULT_OLLAMA_MODEL
    assert isinstance(body["ollama_ready"], bool)
    assert any(p["label"] == "DeepSeek" for p in body["presets"])


def test_put_cloud_saves_key_encrypted(tmp_data):
    db.init_db()
    resp = _client().put(
        "/api/settings/model",
        json={
            "kind": "cloud",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": "sk-test-123",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["kind"] == "cloud"
    assert body["has_key"] is True
    assert "sk-test-123" not in json.dumps(body, ensure_ascii=False)
    # 保存接口也要返回徽章状态，否则前端 setConfig 后“本地 可用”会退回“未连接”
    assert isinstance(body["ollama_ready"], bool)
    assert isinstance(body["ollama_models"], list)
    assert "presets" in body

    with db.connect() as conn:
        raw = rs.get_setting(conn, factory.SECRET_CLOUD_KEY)
        assert raw.startswith("dpapi:")
        assert "sk-test-123" not in raw
        assert rs.get_secret(conn, factory.SECRET_CLOUD_KEY) == "sk-test-123"


def test_put_without_key_keeps_existing_key(tmp_data):
    db.init_db()
    client = _client()
    client.put(
        "/api/settings/model",
        json={"kind": "cloud", "model": "deepseek-chat", "api_key": "sk-keep"},
    )
    body = client.put(
        "/api/settings/model",
        json={"kind": "cloud", "model": "deepseek-reasoner", "api_key": ""},
    ).json()
    assert body["has_key"] is True
    assert body["model"] == "deepseek-reasoner"
    with db.connect() as conn:
        assert rs.get_secret(conn, factory.SECRET_CLOUD_KEY) == "sk-keep"


def test_invalid_kind_rejected(tmp_data):
    db.init_db()
    resp = _client().put("/api/settings/model", json={"kind": "gpt"})
    assert resp.status_code == 400


def test_cloud_kind_without_key_raises(tmp_data):
    db.init_db()
    _client().put("/api/settings/model", json={"kind": "cloud"})
    with db.connect() as conn:
        with pytest.raises(ExtractionError):
            factory.build_provider(conn)


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


def test_cloud_provider_sends_bearer_and_parses(monkeypatch):
    captured = {}

    def fake_post(url, json=None, headers=None, timeout=None, trust_env=None):
        captured.update(url=url, body=json, headers=headers)
        return _Resp(
            200, {"choices": [{"message": {"content": '[{"field": "爱好"}]'}}]}
        )

    monkeypatch.setattr("app.extract.provider.httpx.post", fake_post)
    provider = CloudProvider("https://api.deepseek.com/v1", "deepseek-chat", "sk-x")
    out = provider.complete("sys", "user")
    assert out.startswith('[{"field"')
    assert captured["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer sk-x"
    assert captured["body"]["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize(
    "status,needle",
    [(401, "Key 无效"), (403, "Key 无效"), (429, "限流"), (404, "不存在")],
)
def test_cloud_provider_maps_errors(monkeypatch, status, needle):
    monkeypatch.setattr(
        "app.extract.provider.httpx.post",
        lambda *a, **k: _Resp(status, {}),
    )
    provider = CloudProvider("https://x/v1", "m", "k")
    with pytest.raises(ExtractionError) as exc:
        provider.complete("sys", "user")
    assert needle in str(exc.value)


def test_model_test_endpoint_ok(tmp_data, monkeypatch):
    db.init_db()
    _client().put(
        "/api/settings/model",
        json={"kind": "cloud", "model": "deepseek-chat", "api_key": "sk-ok"},
    )

    class Fake:
        name = "cloud"
        model = "deepseek-chat"

        def complete(self, system, user):
            return "[]"

    monkeypatch.setattr(factory, "build_provider", lambda conn, probe=True: Fake())
    resp = _client().post("/api/settings/model/test")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


def test_model_test_endpoint_reports_error(tmp_data, monkeypatch):
    db.init_db()
    _client().put(
        "/api/settings/model",
        json={"kind": "cloud", "model": "deepseek-chat", "api_key": "sk-bad"},
    )
    monkeypatch.setattr(
        "app.extract.provider.httpx.post", lambda *a, **k: _Resp(401, {})
    )
    resp = _client().post("/api/settings/model/test")
    assert resp.status_code == 400
    assert "Key 无效" in resp.json()["detail"]