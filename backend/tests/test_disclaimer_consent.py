"""隐私声明 / 微信读取风险两份确认的后端契约测试。

契约（与前端约定）：
- GET  /api/meta -> {"disclaimer_acked": bool, "wechat_read_risk_acked": bool}
- POST /api/disclaimer/ack  body {"kind": "disclaimer" | "wechat_risk"}
  缺省 body 按 disclaimer 处理（兼容老前端）；非法 kind -> 400
"""

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import settings as rs

META_URL = "/api/meta"
ACK_URL = "/api/disclaimer/ack"
META_KEYS = {"disclaimer_acked", "wechat_read_risk_acked"}


def _setting(key):
    """读 settings 表原始值，用于确认到底写了哪个 key（而不只是看接口回显）。"""
    with db.connect() as conn:
        return rs.get_setting(conn, key)


def _meta(client):
    response = client.get(META_URL)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == META_KEYS
    return body


def test_meta_reports_two_flags_false_initially(tmp_data):
    db.init_db()

    body = _meta(TestClient(app))

    assert body["disclaimer_acked"] is False
    assert body["wechat_read_risk_acked"] is False
    # 初始状态不应有任何一个确认位落库
    assert _setting("disclaimer_acked") is None
    assert _setting("wechat_read_risk_acked") is None


def test_ack_disclaimer_sets_only_disclaimer(tmp_data):
    db.init_db()
    client = TestClient(app)

    response = client.post(ACK_URL, json={"kind": "disclaimer"})

    assert response.status_code == 200
    assert response.json() == {"ok": True, "kind": "disclaimer"}
    assert _meta(client) == {
        "disclaimer_acked": True,
        "wechat_read_risk_acked": False,
    }
    assert _setting("disclaimer_acked") == "1"
    assert _setting("wechat_read_risk_acked") is None


def test_ack_wechat_risk_sets_only_wechat_flag(tmp_data):
    db.init_db()
    client = TestClient(app)

    response = client.post(ACK_URL, json={"kind": "wechat_risk"})

    assert response.status_code == 200
    assert response.json() == {"ok": True, "kind": "wechat_risk"}
    assert _meta(client) == {
        "disclaimer_acked": False,
        "wechat_read_risk_acked": True,
    }
    assert _setting("wechat_read_risk_acked") == "1"
    assert _setting("disclaimer_acked") is None


def test_ack_without_body_falls_back_to_disclaimer(tmp_data):
    """老前端不带 body 调用，必须仍然成功且按隐私声明处理。"""
    db.init_db()
    client = TestClient(app)

    response = client.post(ACK_URL)

    assert response.status_code == 200
    assert response.json() == {"ok": True, "kind": "disclaimer"}
    assert _meta(client) == {
        "disclaimer_acked": True,
        "wechat_read_risk_acked": False,
    }


def test_ack_empty_object_defaults_to_disclaimer(tmp_data):
    db.init_db()
    client = TestClient(app)

    response = client.post(ACK_URL, json={})

    assert response.status_code == 200
    assert response.json() == {"ok": True, "kind": "disclaimer"}
    assert _setting("disclaimer_acked") == "1"
    assert _setting("wechat_read_risk_acked") is None


@pytest.mark.parametrize("bad_kind", ["wechat", "risk", ""])
def test_ack_rejects_unknown_kind(tmp_data, bad_kind):
    db.init_db()
    client = TestClient(app)

    response = client.post(ACK_URL, json={"kind": bad_kind})

    assert response.status_code == 400
    assert response.json()["detail"] == "kind 只支持 disclaimer / wechat_risk"
    # 非法请求不能产生任何副作用
    assert _meta(client) == {
        "disclaimer_acked": False,
        "wechat_read_risk_acked": False,
    }


def test_ack_both_kinds_independently(tmp_data):
    """两个确认位互不覆盖：先声明后风险确认，应同时为 True。"""
    db.init_db()
    client = TestClient(app)

    assert client.post(ACK_URL, json={"kind": "disclaimer"}).status_code == 200
    assert client.post(ACK_URL, json={"kind": "wechat_risk"}).status_code == 200

    assert _meta(client) == {
        "disclaimer_acked": True,
        "wechat_read_risk_acked": True,
    }


def test_revoke_wechat_risk_keeps_disclaimer(tmp_data):
    """撤销直读风险确认后，隐私声明确认位必须原样保留。"""
    db.init_db()
    client = TestClient(app)
    assert client.post(ACK_URL, json={"kind": "disclaimer"}).status_code == 200
    assert client.post(ACK_URL, json={"kind": "wechat_risk"}).status_code == 200
    assert _meta(client) == {
        "disclaimer_acked": True,
        "wechat_read_risk_acked": True,
    }

    response = client.delete(ACK_URL, params={"kind": "wechat_risk"})

    assert response.status_code == 200
    assert response.json() == {"ok": True, "kind": "wechat_risk", "value": False}
    assert _meta(client) == {
        "disclaimer_acked": True,
        "wechat_read_risk_acked": False,
    }
    assert _setting("wechat_read_risk_acked") == "0"
    assert _setting("disclaimer_acked") == "1"


def test_revoke_defaults_to_wechat_risk_and_is_idempotent(tmp_data):
    db.init_db()
    client = TestClient(app)
    assert client.post(ACK_URL, json={"kind": "wechat_risk"}).status_code == 200

    first = client.delete(ACK_URL)
    second = client.delete(ACK_URL)

    assert first.status_code == 200
    assert first.json() == {"ok": True, "kind": "wechat_risk", "value": False}
    assert second.status_code == 200
    assert _meta(client)["wechat_read_risk_acked"] is False


@pytest.mark.parametrize("bad_kind", ["disclaimer", "wechat", ""])
def test_revoke_rejects_non_wechat_risk_kind(tmp_data, bad_kind):
    db.init_db()
    client = TestClient(app)
    assert client.post(ACK_URL, json={"kind": "wechat_risk"}).status_code == 200

    response = client.delete(ACK_URL, params={"kind": bad_kind})

    assert response.status_code == 400
    assert response.json()["detail"] == "DELETE 仅支持 kind=wechat_risk"
    # 非法撤销请求不能改动任何确认位（含 disclaimer 本身）
    assert _meta(client) == {
        "disclaimer_acked": False,
        "wechat_read_risk_acked": True,
    }