"""行对象 → 领域模型的映射。

contact_from_row 必须兼容旧库：迁移新增的列在老库行里不存在，
此时要用安全默认值，而不是抛 KeyError 把整个列表接口打挂。
"""

import json

from app import db
from app.models import contact_from_row, message_from_row


def _row(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()


def test_contact_from_row_reads_every_column(tmp_data):
    db.init_db()
    conn = db.connect()
    try:
        conn.execute(
            "insert into contacts(primary_name, aliases_json, tags_json, follow_cycle_days,"
            " last_contact_at, next_due_at, wechat_id, created_at, updated_at)"
            " values ('张三', ?, ?, 14, '2024-05-01T10:00:00', '2024-05-15T10:00:00',"
            " 'wx_zhangsan', '2024-01-01T00:00:00', '2024-01-01T00:00:00')",
            (json.dumps(["小张"], ensure_ascii=False), json.dumps(["同事"], ensure_ascii=False)),
        )
        conn.commit()
        contact = contact_from_row(_row(conn, "select * from contacts"))
    finally:
        conn.close()

    assert contact.id == 1
    assert contact.primary_name == "张三"
    assert contact.aliases == ["小张"]
    assert contact.tags == ["同事"]
    assert contact.follow_cycle_days == 14
    assert contact.last_contact_at == "2024-05-01T10:00:00"
    assert contact.next_due_at == "2024-05-15T10:00:00"
    assert contact.wechat_id == "wx_zhangsan"
    assert contact.is_starred == 0
    assert contact.tier == "unknown"
    assert contact.relation == "other"
    assert contact.relation_source == "default"
    assert (contact.is_demo, contact.archived) == (0, 0)
    assert (contact.message_count, contact.fact_count) == (0, 0)
    assert contact.last_text is None


def test_contact_from_row_uses_defaults_for_legacy_schema(tmp_data):
    db.init_db()
    conn = db.connect()
    try:
        conn.execute(
            "create table legacy_contacts(id integer primary key, primary_name text,"
            " aliases_json text, tags_json text, follow_cycle_days integer,"
            " last_contact_at text, next_due_at text, wechat_id text)"
        )
        conn.execute("insert into legacy_contacts values (7, '老库联系人', null, null, null, null, null, null)")
        contact = contact_from_row(_row(conn, "select * from legacy_contacts"))
    finally:
        conn.close()

    assert contact.id == 7
    assert contact.aliases == []
    assert contact.tags == []
    assert contact.tier == "unknown"
    assert contact.relation == "other"
    assert contact.relation_source == "default"
    assert (contact.is_starred, contact.is_demo, contact.archived) == (0, 0, 0)
    assert (contact.message_count, contact.fact_count) == (0, 0)
    assert contact.last_text is None


def test_contact_from_row_keeps_empty_json_arrays(tmp_data):
    db.init_db()
    conn = db.connect()
    try:
        conn.execute(
            "insert into contacts(primary_name, aliases_json, tags_json, created_at, updated_at)"
            " values ('李四', '[]', '[]', '2024-01-01T00:00:00', '2024-01-01T00:00:00')"
        )
        conn.commit()
        contact = contact_from_row(_row(conn, "select * from contacts"))
    finally:
        conn.close()
    assert contact.aliases == [] and contact.tags == []


def test_message_from_row_maps_all_columns(tmp_data):
    db.init_db()
    conn = db.connect()
    try:
        conn.execute("insert into sources(kind, path, imported_at) values ('chat', 'x.csv', 'now')")
        conn.execute(
            "insert into contacts(primary_name, created_at, updated_at)"
            " values ('王五', '2024-01-01T00:00:00', '2024-01-01T00:00:00')"
        )
        conn.execute(
            "insert into messages(contact_id, source_id, ts, sender, text, sha1)"
            " values (1, 1, '2024-01-01T10:00:00', 'them', '你好', 'sha1')"
        )
        conn.commit()
        message = message_from_row(_row(conn, "select * from messages"))
    finally:
        conn.close()

    assert message.id == 1
    assert message.contact_id == 1
    assert message.source_id == 1
    assert message.ts == "2024-01-01T10:00:00"
    assert message.sender == "them"
    assert message.text == "你好"