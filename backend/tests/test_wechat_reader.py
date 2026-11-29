import sqlite3
from pathlib import Path

import pytest

from app.wechat import reader


@pytest.fixture
def v39_db(tmp_path):
    p = tmp_path / "MSG0.db"
    conn = sqlite3.connect(p)
    conn.executescript(
        """
      create table Contact(UserName text, NickName text, Remark text);
      create table MSG(localId integer primary key, StrTalker text, IsSender integer,
                       CreateTime integer, StrContent text, Type integer);
      insert into Contact values('wxid_a','阿强','强哥');
      insert into MSG values(1,'wxid_a',0,1700000000,'周末去爬山','1');
      insert into MSG values(2,'wxid_a',1,1700000060,'好呀','1');
    """
    )
    conn.commit()
    conn.close()
    return p


def test_read_contacts_prefers_remark(v39_db):
    assert reader.read_contacts(v39_db, "3.9") == [reader.WeChatContact("wxid_a", "强哥")]


def test_read_messages_maps_fields(v39_db):
    msgs = reader.read_messages(v39_db, "3.9")
    assert msgs[0].talker == "wxid_a" and msgs[0].is_sender is False
    assert msgs[0].text == "周末去爬山" and msgs[0].kind == "text"


def test_max_rowid_supports_incremental(v39_db):
    assert reader.max_rowid(v39_db, "3.9") == 2


def test_unknown_schema_raises(tmp_path):
    p = tmp_path / "x.db"
    conn = sqlite3.connect(p)
    conn.execute("create table foo(a)")
    conn.commit()
    conn.close()
    with pytest.raises(reader.UnsupportedSchema) as ei:
        reader.read_contacts(p, "4.0")
    assert "未适配" in str(ei.value)