from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import brief
from app.repo import contacts as rc
from app.repo import messages as rm
from app.repo import sources as rs


def test_recent_talk_skips_noise_and_me(tmp_data):
    db.init_db()
    now = datetime.now()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "接话对象")
        sid = rs.create_source(conn, "chat", "t.csv")
        rm.insert_messages(
            conn,
            cid,
            sid,
            [
                ((now - timedelta(days=3)).isoformat(timespec="seconds"), "them", "？？！"),
                ((now - timedelta(days=2)).isoformat(timespec="seconds"), "me", "我最近在准备考试"),
                ((now - timedelta(days=1)).isoformat(timespec="seconds"), "them", "最近在准备换工作，面试了两家"),
            ],
        )
        data = brief.build(conn, cid)
    assert len(data["recent_talk"]) == 1
    assert "换工作" in data["recent_talk"][0]["text"]


def test_brief_endpoint_includes_recent_talk(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "空对象")
    body = TestClient(app).get(f"/api/contacts/{cid}/brief").json()
    assert body["recent_talk"] == []
