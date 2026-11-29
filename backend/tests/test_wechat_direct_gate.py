"""微信直读默认关闭的守护测试（合规评估 §3：需二次确认才开启）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import db
from app.main import app


def _client() -> TestClient:
    db.init_db()
    return TestClient(app)


def test_direct_is_off_by_default(tmp_data):
    client = _client()
    assert client.get("/api/wechat/direct").json() == {"enabled": False}


def test_scan_and_import_are_blocked_when_off(tmp_data):
    client = _client()
    scan = client.get("/api/wechat/scan")
    assert scan.status_code == 403
    assert "默认关闭" in scan.json()["detail"]

    imported = client.post("/api/wechat/import", json={"account_dir": str(tmp_data)})
    assert imported.status_code == 403


def test_enable_requires_explicit_confirm(tmp_data):
    client = _client()
    rejected = client.post("/api/wechat/direct", json={"enabled": True, "confirm": False})
    assert rejected.status_code == 400
    assert "确认" in rejected.json()["detail"]

    ok = client.post("/api/wechat/direct", json={"enabled": True, "confirm": True})
    assert ok.status_code == 200
    assert ok.json() == {"enabled": True}
    assert client.get("/api/wechat/direct").json() == {"enabled": True}
    # 开启后扫描不再被 403 拦截（目录不存在时是 200 空列表或 400 布局错误）
    assert client.get("/api/wechat/scan").status_code != 403


def test_disable_restores_the_gate(tmp_data):
    client = _client()
    client.post("/api/wechat/direct", json={"enabled": True, "confirm": True})
    client.post("/api/wechat/direct", json={"enabled": False})
    assert client.get("/api/wechat/scan").status_code == 403