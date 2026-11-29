from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import contacts as rc


def _contact(name: str, tags: list[str] | None = None, messages: int = 0) -> int:
    from app.repo import messages as rm

    with db.connect() as conn:
        cid = rc.create_contact(conn, name)
        if tags:
            import json

            conn.execute(
                "update contacts set tags_json = ? where id = ?",
                (json.dumps(tags, ensure_ascii=False), cid),
            )
            conn.commit()
        if messages:
            from app.repo import sources as rs

            sid = rs.get_or_create_source(conn, "chat", "s.csv")
            rm.insert_messages(
                conn,
                cid,
                sid,
                [
                    ((datetime(2026, 1, 1) + timedelta(minutes=i)).isoformat(timespec="seconds"), "them", "内容")
                    for i in range(messages)
                ],
            )
    return cid


def test_counts_endpoint(tmp_data):
    db.init_db()
    _contact("甲")
    _contact("顺丰速运")
    body = TestClient(app).get("/api/contacts/counts").json()
    assert body["people"] == 1
    assert body["service"] == 1
    assert body["archived"] == 0


def test_sort_by_messages_and_name(tmp_data):
    db.init_db()
    _contact("少量", messages=2)
    _contact("多量", messages=9)
    client = TestClient(app)
    by_messages = client.get("/api/contacts?sort=messages").json()["items"]
    assert by_messages[0]["primary_name"] == "多量"
    by_name = client.get("/api/contacts?sort=name").json()["items"]
    assert by_name[0]["primary_name"] == "多量"  # 「多」在「少」前（unicode）


def test_tag_filter(tmp_data):
    db.init_db()
    _contact("有标签", tags=["同事"])
    _contact("没标签")
    items = TestClient(app).get("/api/contacts?tag=同事").json()["items"]
    assert [c["primary_name"] for c in items] == ["有标签"]


def test_upload_creates_temp_file(tmp_data):
    db.init_db()
    csv = "时间,发送人,内容\n2026-01-01 10:00:00,对方,你好\n".encode("utf-8")
    resp = TestClient(app).post(
        "/api/import/upload?name=聊天.csv",
        content=csv,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["size"] == len(csv)
    from pathlib import Path

    assert Path(body["path"]).exists()
    preview = TestClient(app).post("/api/import/preview", json={"path": body["path"]}).json()
    assert preview["total_rows"] == 1


def test_upload_rejects_wrong_type(tmp_data):
    db.init_db()
    resp = TestClient(app).post(
        "/api/import/upload?name=evil.exe",
        content=b"x",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert resp.status_code == 400


def test_data_path_endpoint(tmp_data):
    db.init_db()
    body = TestClient(app).get("/api/data/path").json()
    assert body["path"].endswith("contactvault.db")
