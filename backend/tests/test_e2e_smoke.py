import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app import config, db
from app.main import app

FIX = Path(__file__).parent / "fixtures"


def _fixture_in_uploads(name: str = "chat_utf8.csv") -> Path:
    uploads = config.data_dir() / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    target = uploads / name
    shutil.copyfile(FIX / name, target)
    return target


def test_note_creates_contact_when_needed(tmp_data):
    db.init_db()
    r = TestClient(app).post(
        "/api/notes", json={"contact_id": None, "contact_name": "孙七", "text": "见面聊到他养猫"}
    )
    assert r.status_code == 200 and r.json()["event_id"] > 0


def test_full_flow(tmp_data):
    db.init_db()
    c = TestClient(app)
    path = _fixture_in_uploads()
    prev = c.post("/api/import/preview", json={"path": str(path)}).json()
    body = {
        "path": str(path),
        "mapping": prev["mapping"],
        "contact_id": None,
        "contact_name": "张三",
    }
    commit = c.post("/api/import/commit", json=body).json()
    cid = commit["contact_id"]
    assert c.get(f"/api/contacts/{cid}/messages").json()["items"]
    assert c.get("/api/search", params={"q": "吉他"}).json()["items"][0]["contact_name"] == "张三"