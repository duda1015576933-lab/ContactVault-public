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


def test_preview_returns_columns(tmp_data):
    db.init_db()
    body = TestClient(app).post(
        "/api/import/preview", json={"path": str(_fixture_in_uploads())}
    ).json()
    assert body["columns"] == ["时间", "发送人", "内容"]


def test_lookup_reports_existing_contact(tmp_data):
    db.init_db()
    from app.repo import contacts as rc

    with db.connect() as conn:
        cid = rc.create_contact(conn, "查重对象")
    client = TestClient(app)
    hit = client.get("/api/contacts/lookup", params={"name": "查重对象"}).json()
    assert hit == {"exists": True, "contact_id": cid}
    miss = client.get("/api/contacts/lookup", params={"name": "没有的人"}).json()
    assert miss == {"exists": False, "contact_id": None}