import pytest

from app import db
from app.repo import contacts as rc
from app.repo import messages as rm
from app.repo import sources as rs


@pytest.fixture(autouse=True)
def _db(tmp_data):
    db.init_db()


def test_reimport_same_rows_skips_all():
    with db.connect() as conn:
        cid = rc.create_contact(conn, "王五")
        sid = rs.create_source(conn, "chat", "a.csv")
        rows = [("2024-01-01T10:00:00", "them", "在吗"), ("2024-01-01T10:01:00", "me", "在")]
        assert rm.insert_messages(conn, cid, sid, rows) == (2, 0)
        assert rm.insert_messages(conn, cid, sid, rows) == (0, 2)


def test_list_messages_is_paged_newest_first():
    with db.connect() as conn:
        cid = rc.create_contact(conn, "赵六")
        sid = rs.create_source(conn, "chat", "b.csv")
        rows = [(f"2024-01-0{d+1}T10:00:00", "them", f"m{d}") for d in range(5)]
        rm.insert_messages(conn, cid, sid, rows)
        first = rm.list_messages(conn, cid, limit=2)
        assert [m.text for m in first] == ["m4", "m3"]
        second = rm.list_messages(conn, cid, limit=2, offset=2)
        assert [m.text for m in second] == ["m2", "m1"]