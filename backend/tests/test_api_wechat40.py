import hashlib
import shutil
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.wechat import importer, wcdb


def _fixtures(root: Path):
    db_storage = root / "db_storage"
    (db_storage / "contact").mkdir(parents=True)
    (db_storage / "message").mkdir(parents=True)
    contact = db_storage / "contact" / "contact.db"
    conn = sqlite3.connect(contact)
    conn.executescript(
        """
        create table contact(id integer primary key, username text, remark text, nick_name text, delete_flag integer);
        insert into contact values(2, 'wxid_friend', '阿强', '强', 0);
        """
    )
    conn.commit()
    conn.close()
    message = db_storage / "message" / "message_0.db"
    table = "Msg_" + hashlib.md5("wxid_friend".encode()).hexdigest()
    conn = sqlite3.connect(message)
    conn.executescript(
        f"""
        create table Name2Id(user_name text);
        insert into Name2Id values('wxid_me');
        insert into Name2Id values('wxid_friend');
        create table "{table}"(local_id integer primary key, local_type integer,
            real_sender_id integer, create_time integer, message_content text);
        insert into "{table}" values(1, 1, 2, 1700000000, '周末去爬山');
        insert into "{table}" values(2, 3, 2, 1700000060, '<img />');
        """
    )
    conn.commit()
    conn.close()
    return db_storage, table


def test_import_40_reads_text_only_and_is_incremental(tmp_data, monkeypatch):
    db.init_db()
    account_dir = tmp_data / "wxid_me_a5ae"
    db_storage, table = _fixtures(account_dir)

    def fake_scan(src, keys_file, log=print):
        keys_file.write_text("{}", encoding="utf-8")
        return {}

    def fake_decrypt(src, out_dir, keys_file, log=print):
        shutil.copytree(src, out_dir, dirs_exist_ok=True)
        return {}

    monkeypatch.setattr(wcdb, "scan_keys", fake_scan)
    monkeypatch.setattr(wcdb, "decrypt_all", fake_decrypt)

    client = TestClient(app)
    body = client.post(
        "/api/wechat/import", json={"account_dir": str(account_dir), "key_hex": None}
    ).json()
    assert body["messages"] == 1
    assert body["contacts"] == 1

    again = client.post(
        "/api/wechat/import", json={"account_dir": str(account_dir), "key_hex": None}
    ).json()
    assert again["messages"] == 0

    with db.connect() as conn:
        rows = conn.execute("select text from messages").fetchall()
    assert [r["text"] for r in rows] == ["周末去爬山"]

@pytest.fixture(autouse=True)
def _enable_wechat_direct(tmp_data):
    """微信直读默认关闭（合规评估 §3）；本文件专测导入链路，先显式开启。"""
    from app.repo import settings as rs

    db.init_db()
    with db.connect() as conn:
        rs.set_setting(conn, "wechat_direct_enabled", "1")
