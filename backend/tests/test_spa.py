from fastapi.testclient import TestClient

from app import db
from app.main import app


def test_spa_route_serves_index(tmp_data):
    db.init_db()
    r = TestClient(app).get("/contacts/1")
    assert r.status_code == 200
    assert 'id="root"' in r.text


def test_api_route_not_shadowed(tmp_data):
    db.init_db()
    assert TestClient(app).get("/api/health").json() == {"status": "ok"}


def test_unknown_api_path_returns_json_404(tmp_data):
    db.init_db()
    r = TestClient(app).get("/api/does-not-exist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")