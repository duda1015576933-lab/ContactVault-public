import hashlib
import sqlite3
from pathlib import Path

import pytest

from app.wechat import reader40


def _mk(tmp_path: Path):
    contact = tmp_path / "contact.db"
    conn = sqlite3.connect(contact)
    conn.executescript(
        """
        create table contact(id integer primary key, username text, remark text, nick_name text, delete_flag integer);
        insert into contact values(1, 'wxid_me', '', '我', 0);
        insert into contact values(2, 'wxid_friend', '阿强', '强', 0);
        insert into contact values(3, '123@chatroom', '', '群', 0);
        """
    )
    conn.commit()
    conn.close()

    message = tmp_path / "message_0.db"
    conn = sqlite3.connect(message)
    table = "Msg_" + hashlib.md5("wxid_friend".encode()).hexdigest()
    conn.executescript(
        f"""
        create table Name2Id(user_name text);
        insert into Name2Id values('wxid_me');
        insert into Name2Id values('wxid_friend');
        create table "{table}"(
            local_id integer primary key, local_type integer, real_sender_id integer,
            create_time integer, message_content text);
        insert into "{table}" values(1, 1, 2, 1700000000, '周末去爬山');
        insert into "{table}" values(2, 1, 1, 1700000060, '好呀');
        insert into "{table}" values(3, 3, 2, 1700000120, '<img />');
        """
    )
    conn.commit()
    conn.close()
    return contact, message, table


def test_reads_contacts_and_skips_groups(tmp_path):
    contact, _, _ = _mk(tmp_path)
    names = [(c.username, c.display_name) for c in reader40.read_contacts(contact)]
    assert names == [("wxid_me", "我"), ("wxid_friend", "阿强")]


def test_maps_sender_and_type(tmp_path):
    contact, message, _ = _mk(tmp_path)
    index = reader40.build_index(contact, message)
    senders = reader40.sender_map(message)
    messages, marks = reader40.read_messages(message, index, senders, me="wxid_me")
    assert [(m.text, m.kind, m.is_sender) for m in messages] == [
        ("周末去爬山", "text", False),
        ("好呀", "text", True),
        ("<img />", "image", False),
    ]
    assert marks


def test_incremental_marks_skip_old_rows(tmp_path):
    contact, message, table = _mk(tmp_path)
    index = reader40.build_index(contact, message)
    senders = reader40.sender_map(message)
    messages, marks = reader40.read_messages(
        message, index, senders, me="wxid_me", since={table: 2}
    )
    assert [m.text for m in messages] == ["<img />"]
def test_account_dir_with_underscore_keeps_direction(tmp_path):
    """真实账号目录是 wxid_xxx_abcd；从它推导出的 me 必须能匹配 Name2Id。"""
    account_dir = "wxid_sample_a5ae"
    contact = tmp_path / "contact.db"
    conn = sqlite3.connect(contact)
    conn.executescript(
        """
        create table contact(id integer primary key, username text, remark text, nick_name text, delete_flag integer);
        insert into contact values(1, 'wxid_sample', '', '我', 0);
        insert into contact values(2, 'wxid_friend', '阿强', '强', 0);
        """
    )
    conn.commit()
    conn.close()

    message = tmp_path / "message_0.db"
    conn = sqlite3.connect(message)
    table = "Msg_" + hashlib.md5("wxid_friend".encode()).hexdigest()
    conn.executescript(
        f"""
        create table Name2Id(user_name text);
        insert into Name2Id values('wxid_sample');
        insert into Name2Id values('wxid_friend');
        create table "{table}"(
            local_id integer primary key, local_type integer, real_sender_id integer,
            create_time integer, message_content text);
        insert into "{table}" values(1, 1, 1, 1700000000, '我这周去重庆');
        insert into "{table}" values(2, 1, 2, 1700000060, '好啊');
        """
    )
    conn.commit()
    conn.close()

    index = reader40.build_index(contact, message)
    me = reader40.self_username(account_dir)
    senders = reader40.sender_map(message)
    messages, _ = reader40.read_messages(message, index, senders, me=me)
    assert [m.is_sender for m in messages] == [True, False]



def test_decode_zstd_compressed_message_and_corrupt_bytes():
    import zstandard

    compressed = zstandard.ZstdCompressor().compress("周末一起去爬山，记得带水".encode("utf-8"))
    assert reader40._decode_content(compressed) == "周末一起去爬山，记得带水"
    assert reader40._decode_content(b"\x28\xb5\x2f\xfdcorrupt-payload") == ""
    assert reader40._decode_content(None) == ""
    assert reader40._decode_content("普通文本") == "普通文本"
