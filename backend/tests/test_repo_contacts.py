import pytest

from app import db
from app.repo import contacts as rc


@pytest.fixture(autouse=True)
def _db(tmp_data):
    db.init_db()


def test_create_then_find_by_alias():
    with db.connect() as conn:
        cid = rc.create_contact(conn, "张三", aliases=["老张"])
        assert rc.find_contact(conn, "老张") == cid
        assert rc.find_contact(conn, "张三") == cid


def test_same_name_twice_creates_two_contacts():
    with db.connect() as conn:
        a = rc.create_contact(conn, "张伟")
        b = rc.create_contact(conn, "张伟")
        assert a != b


def test_wechat_id_lookup_is_separate_from_name():
    with db.connect() as conn:
        cid = rc.create_contact(conn, "阿强")
        rc.set_wechat_id(conn, cid, "wxid_a")
        assert rc.find_contact_by_wechat_id(conn, "wxid_a") == cid
        assert rc.find_contact_by_wechat_id(conn, "wxid_missing") is None