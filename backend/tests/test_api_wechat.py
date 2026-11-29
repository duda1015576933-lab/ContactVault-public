from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.wechat import importer


def _mk_acc(tmp_data, name="wx"):
    root = tmp_data / name
    acc = root / "wxid_a"
    (acc / "Msg" / "Multi").mkdir(parents=True)
    (acc / "Msg" / "Multi" / "MSG0.db").write_bytes(b"x")
    return acc


def _patch(monkeypatch):
    monkeypatch.setattr(importer, "_decrypt_accounts", lambda a, p, w: [Path(w) / "MSG0.db"])
    monkeypatch.setattr(
        importer.reader,
        "read_contacts",
        lambda p, v: [importer.reader.WeChatContact("wxid_a", "阿强")],
    )
    monkeypatch.setattr(
        importer.reader,
        "read_messages",
        lambda p, v, s=0: [
            importer.reader.WeChatMessage("wxid_a", False, "2024-01-01T10:00:00", "text", "周末去爬山")
        ],
    )
    monkeypatch.setattr(importer.reader, "max_rowid", lambda p, v: 1)


def test_import_reports_counts(tmp_data, monkeypatch):
    db.init_db()
    acc = _mk_acc(tmp_data)
    _patch(monkeypatch)
    body = TestClient(app).post(
        "/api/wechat/import", json={"account_dir": str(acc), "key_hex": "ab" * 32}
    ).json()
    assert body == {
        "contacts": 1,
        "messages": 1,
        "skipped": 0,
        "last_rowid": 1,
        "repaired": False,
    }


def test_second_import_skips_everything(tmp_data, monkeypatch):
    db.init_db()
    acc = _mk_acc(tmp_data, "wx2")
    _patch(monkeypatch)
    client = TestClient(app)
    client.post("/api/wechat/import", json={"account_dir": str(acc), "key_hex": "ab" * 32})
    again = client.post(
        "/api/wechat/import", json={"account_dir": str(acc), "key_hex": "ab" * 32}
    ).json()
    assert again["skipped"] == 1


def test_unadapted_dir_returns_400(tmp_data):
    db.init_db()
    d = tmp_data / "nope"
    d.mkdir()
    r = TestClient(app).post("/api/wechat/import", json={"account_dir": str(d), "key_hex": "ab" * 32})
    assert r.status_code == 400 and "未找到微信数据目录" in r.json()["detail"]

@pytest.fixture(autouse=True)
def _enable_wechat_direct(tmp_data):
    """微信直读默认关闭（合规评估 §3）；本文件专测导入链路，先显式开启。"""
    from app.repo import settings as rs

    db.init_db()
    with db.connect() as conn:
        rs.set_setting(conn, "wechat_direct_enabled", "1")
