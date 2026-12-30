import time

import pytest

from app import db
from app.repo import contacts as rc
from app.repo import messages as rm
from app.repo import search as rsearch
from app.repo import sources as rs


@pytest.fixture(autouse=True)
def _db(tmp_data):
    db.init_db()


def _seed(conn, name, texts):
    cid = rc.create_contact(conn, name)
    sid = rs.create_source(conn, "chat", f"{name}.csv")
    rm.insert_messages(
        conn,
        cid,
        sid,
        [(f"2024-02-0{i+1}T10:00:00", "them", t) for i, t in enumerate(texts)],
    )
    return cid


def test_chinese_keyword_search_hits():
    with db.connect() as conn:
        cid = _seed(conn, "陈一", ["周末去爬山了", "最近在学吉他"])
        hits = rsearch.search_messages(conn, "爬山")
        assert [h["contact_id"] for h in hits] == [cid]


def test_two_char_query_falls_back_to_like():
    with db.connect() as conn:
        _seed(conn, "陈二", ["在样例城市丙出差"])
        assert rsearch.search_messages(conn, "样例城市丙")


def test_ten_thousand_messages_search_under_one_second():
    with db.connect() as conn:
        rows = [
            (f"2024-05-01T10:00:{i % 60:02d}", "them", f"第{i}条：周末去爬山")
            for i in range(10000)
        ]
        cid = rc.create_contact(conn, "大批量")
        sid = rs.create_source(conn, "chat", "big.csv")
        rm.insert_messages(conn, cid, sid, rows)
        t0 = time.perf_counter()
        hits = rsearch.search_messages(conn, "爬山", limit=50)
        assert len(hits) == 50
        assert time.perf_counter() - t0 < 1.0



def test_count_messages_and_contacts_matches_separate_counts():
    with db.connect() as conn:
        c1 = _seed(conn, "甲", ["去爬山", "爬山装备齐了"])
        _seed(conn, "乙", ["周末爬山"])
        for q in ("爬山", "爬山装备"):
            merged = rsearch.count_messages_and_contacts(conn, q)
            separate = (
                rsearch.count_messages(conn, q),
                rsearch.count_contacts(conn, q),
            )
            assert merged == separate
        assert rsearch.count_messages_and_contacts(conn, "爬山", contact_id=c1) == (2, 1)
