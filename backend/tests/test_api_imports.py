import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, db
from app.importers.detect import UPLOAD_SUFFIXES, supported_suffixes
from app.main import app

FIX = Path(__file__).parent / "fixtures"


def _fixture_in_uploads(name: str = "chat_utf8.csv") -> Path:
    uploads = config.data_dir() / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    target = uploads / name
    shutil.copyfile(FIX / name, target)
    return target


def test_preview_returns_mapping_and_sample(tmp_data):
    db.init_db()
    path = _fixture_in_uploads()
    r = TestClient(app).post("/api/import/preview", json={"path": str(path)})
    assert r.status_code == 200
    assert r.json()["mapping"]["text"] == "内容"
    assert r.json()["contact_guess"] == "chat_utf8"


def test_commit_creates_contact_when_name_missing(tmp_data):
    db.init_db()
    client = TestClient(app)
    body = {
        "path": str(_fixture_in_uploads()),
        "mapping": {"ts": "时间", "sender": "发送人", "text": "内容"},
        "contact_id": None,
        "contact_name": "张三",
    }
    r = client.post("/api/import/commit", json=body).json()
    assert r["created_contact"] is True and r["inserted"] == 2
    assert client.get(f"/api/contacts/{r['contact_id']}/messages").json()["items"]


def test_commit_defaults_contact_name_to_original_stem(tmp_data):
    db.init_db()
    client = TestClient(app)
    content = (FIX / "chat_utf8.csv").read_bytes()
    uploaded = client.post(
        "/api/import/upload?name=张三聊天.csv",
        content=content,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 200, uploaded.text
    data = uploaded.json()
    assert data["stem"] == "张三聊天"

    preview = client.post("/api/import/preview", json={"path": data["path"]}).json()
    assert preview["contact_guess"] == data["stem"]

    committed = client.post(
        "/api/import/commit",
        json={
            "path": data["path"],
            "mapping": preview["mapping"],
            "contact_id": None,
            "contact_name": None,
            "new_contact": True,
        },
    )
    assert committed.status_code == 200, committed.text
    contact = client.get(f"/api/contacts/{committed.json()['contact_id']}").json()
    assert contact["primary_name"] == "张三聊天"


@pytest.mark.parametrize(
    "name,expected",
    [
        ("a<b>c:d.csv", "abcd"),
        ('<>:"|?*.csv', "upload"),
        ("a..b.csv", "ab"),
        ("  张三 聊天  .csv", "张三 聊天"),
        ("x" * 41 + ".csv", "x" * 40),
        ("张三聊天记录.csv", "张三聊天记录"),
        ("note.md", "note"),
        ("CON.csv", "CON"),
    ],
)
def test_upload_stem_is_cleaned_and_matches_contact_guess(tmp_data, name, expected):
    """R2/D-03：/upload 返回的 stem 必须与预览 contact_guess 同源（均为清洗后名称）。"""
    db.init_db()
    client = TestClient(app)
    if name.lower().endswith(".csv"):
        content = (FIX / "chat_utf8.csv").read_bytes()
    else:
        content = "2026-01-01 10:00:00 对方: 你好\n".encode()

    uploaded = client.post(
        "/api/import/upload",
        params={"name": name},
        content=content,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 200, uploaded.text
    data = uploaded.json()
    assert data["stem"] == expected
    assert data["name"] == name  # 原始文件名语义不变

    preview = client.post("/api/import/preview", json={"path": data["path"]})
    assert preview.status_code == 200, preview.text
    assert preview.json()["contact_guess"] == data["stem"]


def test_second_commit_reports_skipped(tmp_data):
    db.init_db()
    client = TestClient(app)
    body = {
        "path": str(_fixture_in_uploads()),
        "mapping": {"ts": "时间", "sender": "发送人", "text": "内容"},
        "contact_id": None,
        "contact_name": "张三",
    }
    client.post("/api/import/commit", json=body)
    assert client.post("/api/import/commit", json=body).json()["skipped"] == 2


def test_missing_file_returns_400_with_chinese_message(tmp_data):
    db.init_db()
    uploads = config.data_dir() / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    path = uploads / "nope.csv"
    r = TestClient(app).post("/api/import/preview", json={"path": str(path)})
    assert r.status_code == 400 and "找不到文件" in r.json()["detail"]


def test_upload_accepts_markdown_and_previews_as_txt(tmp_data):
    db.init_db()
    client = TestClient(app)
    uploaded = client.post(
        "/api/import/upload?name=notes.md",
        content="2026-01-01 10:00:00 对方: 你好\n".encode(),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 200, uploaded.text
    preview = client.post("/api/import/preview", json={"path": uploaded.json()["path"]})
    assert preview.status_code == 200, preview.text
    assert preview.json()["kind"] == "txt"
    assert preview.json()["total_rows"] == 1


def test_upload_suffix_set_matches_detector():
    assert supported_suffixes() == UPLOAD_SUFFIXES


def test_multi_contact_csv_preview_and_split_commit(tmp_data):
    db.init_db()
    client = TestClient(app)
    csv_text = (
        "联系人,StrTime,IsSender,StrContent\n"
        "张三,2026-01-01 10:00:00,0,我下周去杭州\n"
        "张三,2026-01-01 10:01:00,1,好的\n"
        "李四,2026-01-02 09:00:00,0,我不吃香菜\n"
    )
    uploaded = client.post(
        "/api/import/upload?name=all.csv",
        content=csv_text.encode("utf-8"),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 200
    path = uploaded.json()["path"]

    preview = client.post("/api/import/preview", json={"path": path}).json()
    assert preview["mapping"]["contact"] == "联系人"
    assert preview["mapping"]["ts"] == "StrTime"
    assert {c["name"]: c["count"] for c in preview["contacts_detected"]} == {"张三": 2, "李四": 1}

    committed = client.post(
        "/api/import/commit",
        json={"path": path, "mapping": preview["mapping"], "split_by_contact": True},
    )
    assert committed.status_code == 200, committed.text
    data = committed.json()
    assert data["multi_contact"] is True
    assert data["contacts_created"] == 2
    assert data["inserted"] == 3

    items = client.get("/api/contacts?view=people").json()["items"]
    names = {c["primary_name"] for c in items}
    assert {"张三", "李四"} <= names
    zhang = next(c for c in items if c["primary_name"] == "张三")
    msgs = client.get(f"/api/contacts/{zhang['id']}/messages").json()["items"]
    senders = {m["text"]: m["sender"] for m in msgs}
    assert senders == {"我下周去杭州": "them", "好的": "me"}


def test_commit_normalizes_self_sender(tmp_data):
    db.init_db()
    client = TestClient(app)
    csv_text = (
        "时间,发言人,消息内容\n"
        "2026-01-01 10:00:00,小明,明天见面\n"
        "2026-01-01 10:01:00,老王,没问题\n"
    )
    uploaded = client.post(
        "/api/import/upload?name=laowang.csv",
        content=csv_text.encode("utf-8"),
        headers={"Content-Type": "application/octet-stream"},
    ).json()
    preview = client.post("/api/import/preview", json={"path": uploaded["path"]}).json()
    assert preview["senders"] == ["小明", "老王"]

    committed = client.post(
        "/api/import/commit",
        json={
            "path": uploaded["path"],
            "mapping": preview["mapping"],
            "contact_name": "老王",
            "self_sender": "小明",
        },
    ).json()
    msgs = client.get(f"/api/contacts/{committed['contact_id']}/messages").json()["items"]
    senders = {m["text"]: m["sender"] for m in msgs}
    assert senders == {"明天见面": "me", "没问题": "them"}