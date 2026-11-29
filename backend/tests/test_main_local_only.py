"""仅本机访问中间件与 SPA 静态兜底。

local_only 是唯一一道「服务只监听本机」的兜底（防 DNS rebinding）：
Host 不在白名单必须 403。spa 必须挡住 ../ 路径穿越，只允许 dist 内部的文件。
"""

from pathlib import Path

import pytest
from fastapi.responses import FileResponse, JSONResponse
from fastapi.testclient import TestClient

from app import main as main_mod
from app.main import app


@pytest.fixture
def dist(tmp_path, monkeypatch):
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text('<!doctype html><div id="root"></div>', encoding="utf-8")
    (folder / "manifest.json").write_text('{"name": "ContactVault"}', encoding="utf-8")
    (tmp_path / "secret.txt").write_text("不该被访问", encoding="utf-8")
    monkeypatch.setattr(main_mod, "DIST", folder)
    return folder


@pytest.mark.parametrize(
    "host",
    ["testserver", "localhost", "localhost:8765", "127.0.0.1", "127.0.0.1:8765", "[::1]:8765"],
)
def test_local_only_allows_loopback_hosts(tmp_data, host):
    from app import db

    db.init_db()
    r = TestClient(app).get("/api/health", headers={"host": host})
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


@pytest.mark.parametrize(
    "host",
    ["evil.example.com", "localhost.evil.com", "10.0.0.8:8765", "[::2]:8765", ""],
)
def test_local_only_blocks_foreign_hosts(tmp_data, host):
    r = TestClient(app).get("/api/health", headers={"host": host})
    assert r.status_code == 403
    assert r.json() == {"detail": "仅允许本机访问"}


def test_spa_falls_back_to_index_with_no_store(dist):
    response = main_mod.spa("")
    assert isinstance(response, FileResponse)
    assert Path(response.path) == dist / "index.html"
    assert response.headers["cache-control"] == "no-store, must-revalidate"


def test_spa_serves_existing_file_inside_dist(dist):
    response = main_mod.spa("manifest.json")
    assert isinstance(response, FileResponse)
    assert Path(response.path) == dist / "manifest.json"


def test_spa_rejects_relative_path_traversal(dist):
    response = main_mod.spa("../secret.txt")
    assert isinstance(response, FileResponse)
    assert Path(response.path) == dist / "index.html"
    assert "secret" not in str(response.path)


def test_spa_rejects_nested_path_traversal(dist):
    response = main_mod.spa("assets/../../secret.txt")
    assert isinstance(response, FileResponse)
    assert Path(response.path) == dist / "index.html"


def test_spa_returns_index_for_unknown_client_route(dist):
    response = main_mod.spa("contacts/42")
    assert isinstance(response, FileResponse)
    assert Path(response.path) == dist / "index.html"


def test_spa_returns_json_404_for_unknown_api_path(dist):
    response = main_mod.spa("api/not-a-real-endpoint")
    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    assert "接口不存在" in response.body.decode("utf-8")


def test_unknown_api_route_still_returns_json_via_http(tmp_data):
    from app import db

    db.init_db()
    r = TestClient(app).get("/api/nope")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")