import io
import json
import zipfile

from fastapi.testclient import TestClient

from app import db
from app.main import app


def _seed():
    from app.repo import contacts as rc
    from app.repo import messages as rm
    from app.repo import sources as rs

    with db.connect() as conn:
        cid = rc.create_contact(conn, "周八")
        sid = rs.create_source(conn, "chat", "z.csv")
        rm.insert_messages(conn, cid, sid, [("2024-01-01T10:00:00", "them", "测试正文")])
    return cid


def test_export_contains_database(tmp_data):
    db.init_db()
    _seed()
    r = TestClient(app).get("/api/export")
    assert r.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    assert "contactvault.db" in archive.namelist()


def test_purge_removes_contact_and_messages(tmp_data):
    db.init_db()
    cid = _seed()
    client = TestClient(app)
    assert client.delete(f"/api/contacts/{cid}?purge=true").status_code == 200
    assert client.get(f"/api/contacts/{cid}").status_code == 404
    assert client.get("/api/search", params={"q": "测试正文"}).json()["total"] == 0


def test_disclaimer_state_roundtrip(tmp_data):
    db.init_db()
    client = TestClient(app)
    assert client.get("/api/meta").json()["disclaimer_acked"] is False
    assert client.post("/api/disclaimer/ack").status_code == 200
    assert client.get("/api/meta").json()["disclaimer_acked"] is True


def test_secret_is_not_stored_in_plaintext(tmp_data):
    db.init_db()
    with db.connect() as conn:
        conn.execute("insert into settings(key, value_json) values ('x', 'y')")
    from app.repo import settings as rs

    with db.connect() as conn:
        rs.set_secret(conn, "api_key", "sk-secret-value")
        raw = conn.execute("select value_json from settings where key='api_key'").fetchone()[0]
    assert "sk-secret-value" not in raw
    with db.connect() as conn:
        assert rs.get_secret(conn, "api_key") == "sk-secret-value"


def test_restore_archive_replaces_database(tmp_data):
    db.init_db()
    cid = _seed()
    client = TestClient(app)
    backup = client.get("/api/export").content

    assert client.delete(f"/api/contacts/{cid}?purge=true").status_code == 200
    assert client.get("/api/search", params={"q": "测试正文"}).json()["total"] == 0

    r = client.post(
        "/api/restore",
        content=backup,
        headers={"Content-Type": "application/zip"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert client.get(f"/api/contacts/{cid}").status_code == 200
    assert client.get("/api/search", params={"q": "测试正文"}).json()["total"] == 1
    assert list((tmp_data / "backups").glob("restore-*.db"))


def test_restore_rejects_file_without_database(tmp_data):
    db.init_db()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("notes.txt", "not a database")
    r = TestClient(app).post(
        "/api/restore",
        content=buffer.getvalue(),
        headers={"Content-Type": "application/zip"},
    )
    assert r.status_code == 400