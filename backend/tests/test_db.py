from app import db


def test_init_db_creates_all_tables(tmp_data):
    db.init_db()
    with db.connect() as conn:
        names = {r["name"] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"contacts", "messages", "sources", "facts", "timeline_events",
            "followups", "settings", "import_runs", "messages_fts"} <= names


def test_connect_enables_foreign_keys_and_wal(tmp_data):
    db.init_db()
    with db.connect() as conn:
        assert conn.execute("pragma foreign_keys").fetchone()[0] == 1
        assert conn.execute("pragma journal_mode").fetchone()[0].lower() == "wal"


def test_health_endpoint(tmp_data):
    from fastapi.testclient import TestClient

    from app.main import app

    assert TestClient(app).get("/api/health").json() == {"status": "ok"}