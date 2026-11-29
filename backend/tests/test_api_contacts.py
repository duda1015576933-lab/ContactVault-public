from fastapi.testclient import TestClient

from app import db
from app.repo import contacts as rc
from app.main import app


def test_list_contacts_returns_created(tmp_data):
    db.init_db()
    with db.connect() as conn:
        rc.create_contact(conn, "李四")
    body = TestClient(app).get("/api/contacts").json()
    assert [c["primary_name"] for c in body["items"]] == ["李四"]


def test_get_missing_contact_returns_404(tmp_data):
    db.init_db()
    assert TestClient(app).get("/api/contacts/999").status_code == 404