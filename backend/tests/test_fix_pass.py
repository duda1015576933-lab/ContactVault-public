import shutil
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, db
from app.main import app
from app.wechat import importer, reader


def _client():
    return TestClient(app)


def _fixture_in_uploads(name: str = "chat_utf8.csv") -> Path:
    uploads = config.data_dir() / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    target = uploads / name
    shutil.copyfile(Path(__file__).parent / "fixtures" / name, target)
    return target


def test_utf16_csv_is_decoded_not_500(tmp_data):
    db.init_db()
    path = tmp_data / "uploads" / "utf16.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes("时间,发送人,内容\n2024-01-01 10:00:00,张三,你好\n".encode("utf-16"))
    r = _client().post("/api/import/preview", json={"path": str(path)})
    assert r.status_code == 200
    assert r.json()["mapping"]["text"] == "内容"
    assert r.json()["sample"][0]["text"] == "你好"


def test_sources_are_reused_across_reimports(tmp_data):
    db.init_db()
    csv = _fixture_in_uploads()
    body = {
        "path": str(csv),
        "mapping": {"ts": "时间", "sender": "发送人", "text": "内容"},
        "contact_id": None,
        "contact_name": "张三",
        "new_contact": False,
    }
    client = _client()
    client.post("/api/import/commit", json=body)
    client.post("/api/import/commit", json=body)
    with db.connect() as conn:
        assert conn.execute("select count(*) from sources").fetchone()[0] == 1


def test_same_name_returns_ambiguous_flag_and_can_force_new(tmp_data):
    db.init_db()
    csv = _fixture_in_uploads()
    base = {
        "path": str(csv),
        "mapping": {"ts": "时间", "sender": "发送人", "text": "内容"},
        "contact_id": None,
        "contact_name": "张三",
    }
    client = _client()
    first = client.post("/api/import/commit", json={**base, "new_contact": False}).json()
    second = client.post("/api/import/commit", json={**base, "new_contact": False}).json()
    assert second["ambiguous_existing"] is True
    forced = client.post("/api/import/commit", json={**base, "new_contact": True}).json()
    assert forced["contact_id"] != first["contact_id"]


def test_wechat_scan_with_bad_root_returns_400(tmp_data):
    db.init_db()
    r = _client().get("/api/wechat/scan", params={"root": str(tmp_data / "nowhere")})
    assert r.status_code == 400
    assert "未找到微信数据目录" in r.json()["detail"]


def test_wechat_import_skips_non_text_messages(tmp_data, monkeypatch):
    db.init_db()
    acc_dir = tmp_data / "wx" / "wxid_a"
    (acc_dir / "Msg" / "Multi").mkdir(parents=True)
    (acc_dir / "Msg" / "Multi" / "MSG0.db").write_bytes(b"x")
    monkeypatch.setattr(importer, "_decrypt_accounts", lambda a, p, w: [Path(w) / "MSG0.db"])
    monkeypatch.setattr(importer.reader, "read_contacts", lambda p, v: [reader.WeChatContact("wxid_a", "阿强")])
    monkeypatch.setattr(
        importer.reader,
        "read_messages",
        lambda p, v, s=0: [
            reader.WeChatMessage("wxid_a", False, "2024-01-01T10:00:00", "text", "周末去爬山"),
            reader.WeChatMessage("wxid_a", False, "2024-01-01T10:00:01", "other", "<msg><img/></msg>"),
        ],
    )
    monkeypatch.setattr(importer.reader, "max_rowid", lambda p, v: 2)
    body = _client().post(
        "/api/wechat/import", json={"account_dir": str(acc_dir), "key_hex": "ab" * 32}
    ).json()
    assert body["messages"] == 1


def test_wechat_import_reads_all_message_dbs(tmp_data, monkeypatch):
    db.init_db()
    acc_dir = tmp_data / "wx2" / "wxid_b"
    (acc_dir / "Msg" / "Multi").mkdir(parents=True)
    (acc_dir / "Msg" / "Multi" / "MSG0.db").write_bytes(b"x")
    (acc_dir / "Msg" / "Multi" / "MSG1.db").write_bytes(b"x")
    monkeypatch.setattr(
        importer,
        "_decrypt_accounts",
        lambda a, p, w: [Path(w) / "MSG0.db", Path(w) / "MSG1.db"],
    )
    monkeypatch.setattr(importer.reader, "read_contacts", lambda p, v: [reader.WeChatContact("wxid_b", "小 B")])

    def messages_for(path, version, since=0):
        return [reader.WeChatMessage("wxid_b", False, "2024-01-01T10:00:00", "text", Path(path).name)]

    monkeypatch.setattr(importer.reader, "read_messages", messages_for)
    monkeypatch.setattr(importer.reader, "max_rowid", lambda p, v: 1)
    body = _client().post(
        "/api/wechat/import", json={"account_dir": str(acc_dir), "key_hex": "ab" * 32}
    ).json()
    assert body["messages"] == 2


def test_rejects_non_local_host_header(tmp_data):
    db.init_db()
    r = _client().get("/api/health", headers={"Host": "evil.example.com"})
    assert r.status_code == 403

@pytest.fixture(autouse=True)
def _enable_wechat_direct(tmp_data):
    """微信直读默认关闭（合规评估 §3）；本文件专测导入链路，先显式开启。"""
    from app.repo import settings as rs

    db.init_db()
    with db.connect() as conn:
        rs.set_setting(conn, "wechat_direct_enabled", "1")
