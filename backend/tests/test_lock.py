import pytest
from fastapi.testclient import TestClient

from app import db
from app.api import lock
from app.main import app


@pytest.fixture(autouse=True)
def _fresh_lock():
    lock.reset()
    yield
    lock.reset()


def test_lock_requires_pin_after_enabling(tmp_data):
    db.init_db()
    client = TestClient(app)

    assert client.get("/api/lock/status").json()["enabled"] is False

    r = client.post("/api/lock/setup", json={"pin": "1234", "timeout_minutes": 5})
    assert r.status_code == 200, r.text
    assert r.json() == {"enabled": True, "locked": False, "timeout_minutes": 5}

    assert client.post("/api/lock/lock").status_code == 200
    assert client.get("/api/lock/status").json()["locked"] is True
    assert client.get("/api/contacts").status_code == 423

    assert client.post("/api/lock/unlock", json={"pin": "0000"}).status_code == 400
    assert client.post("/api/lock/unlock", json={"pin": "1234"}).status_code == 200
    assert client.get("/api/contacts").status_code == 200


def test_lock_survives_restart(tmp_data):
    db.init_db()
    client = TestClient(app)
    assert client.post("/api/lock/setup", json={"pin": "2580"}).status_code == 200

    lock.reset()
    assert client.get("/api/lock/status").json()["locked"] is True


def test_disable_requires_current_pin(tmp_data):
    db.init_db()
    client = TestClient(app)
    assert client.post("/api/lock/setup", json={"pin": "1234"}).status_code == 200

    assert client.post("/api/lock/disable", json={"pin": "9999"}).status_code == 400
    r = client.post("/api/lock/disable", json={"pin": "1234"})
    assert r.status_code == 200
    assert r.json()["enabled"] is False
    assert client.get("/api/contacts").status_code == 200


def test_setup_rejects_bad_pin(tmp_data):
    db.init_db()
    client = TestClient(app)
    assert client.post("/api/lock/setup", json={"pin": "12"}).status_code == 400
    assert client.post("/api/lock/setup", json={"pin": "abcd"}).status_code == 400