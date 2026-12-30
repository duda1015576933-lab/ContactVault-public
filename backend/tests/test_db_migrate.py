"""老库迁移：缺列补列、tier 回填、valid_until 补算、重复执行幂等。

用户升级版本后打开的是旧 contactvault.db，迁移一旦漏列或漏算，
详情页会 500，或者短期状态永远不会过期。
"""

import sqlite3

from app import db

LEGACY_SCHEMA = """
create table contacts(
  id integer primary key,
  primary_name text not null,
  aliases_json text not null default '[]',
  wechat_id text,
  tags_json text not null default '[]',
  follow_cycle_days integer,
  last_contact_at text,
  next_due_at text,
  summary text,
  archived integer not null default 0,
  created_at text not null,
  updated_at text not null
);
create table facts(
  id integer primary key,
  contact_id integer not null,
  field text not null,
  value text not null,
  confidence real not null default 1.0,
  source_type text not null,
  source_id integer,
  quote text,
  observed_at text,
  status text not null default 'active',
  created_at text not null
);
"""


def _legacy_db(tmp_data) -> sqlite3.Connection:
    conn = sqlite3.connect(tmp_data / "contactvault.db")
    conn.executescript(LEGACY_SCHEMA)
    conn.execute(
        "insert into contacts(primary_name, created_at, updated_at) values ('张三', 'now', 'now')"
    )
    conn.execute(
        "insert into contacts(primary_name, created_at, updated_at) values ('filehelper', 'now', 'now')"
    )
    conn.executemany(
        "insert into facts(contact_id, field, value, source_type, observed_at, created_at)"
        " values (1, ?, ?, 'chat', ?, 'now')",
        [
            ("健康状况", "感冒", "2024-03-01T10:00:00"),
            ("生日", "3月26日", "2024-03-01T10:00:00"),
            ("职业", "学生", None),
        ],
    )
    conn.commit()
    conn.close()


def _columns(conn, table):
    return {row["name"] for row in conn.execute(f"pragma table_info({table})")}


def test_migration_adds_every_missing_contact_column_and_backfills_tier(tmp_data):
    _legacy_db(tmp_data)
    db.init_db()

    with db.connect() as conn:
        columns = _columns(conn, "contacts")
        tiers = {row["primary_name"]: row["tier"] for row in conn.execute("select * from contacts")}
        starred = conn.execute("select is_starred from contacts where id = 1").fetchone()[0]

    assert {
        "extracted_until",
        "is_starred",
        "extracted_until_id",
        "quiet_snooze_until",
        "last_contact_source",
        "is_demo",
        "tier",
        "relation",
        "relation_source",
    } <= columns
    assert tiers == {"张三": "unknown", "filehelper": "service"}
    assert starred == 0


def test_migration_backfills_valid_until_for_ephemeral_fields_only(tmp_data):
    _legacy_db(tmp_data)
    db.init_db()

    with db.connect() as conn:
        rows = {row["field"]: row["valid_until"] for row in conn.execute("select * from facts")}

    assert rows["健康状况"] == "2024-03-31T10:00:00"
    assert rows["生日"] is None
    assert rows["职业"] is None


def test_migration_is_idempotent(tmp_data):
    _legacy_db(tmp_data)
    db.init_db()
    with db.connect() as conn:
        before = sorted(_columns(conn, "contacts"))

    db.init_db()

    with db.connect() as conn:
        after = sorted(_columns(conn, "contacts"))
        rows = {row["field"]: row["valid_until"] for row in conn.execute("select * from facts")}

    assert after == before
    assert rows["健康状况"] == "2024-03-31T10:00:00"


def test_migration_does_not_rewrite_existing_tier(tmp_data):
    _legacy_db(tmp_data)
    legacy = sqlite3.connect(tmp_data / "contactvault.db")
    try:
        legacy.execute("alter table contacts add column tier text not null default 'unknown'")
        legacy.execute("update contacts set tier = 'service' where id = 1")
        legacy.commit()
    finally:
        legacy.close()

    db.init_db()

    with db.connect() as conn:
        assert conn.execute("select tier from contacts where id = 1").fetchone()[0] == "service"


def test_connect_enables_row_factory_and_foreign_keys(tmp_data):
    db.init_db()
    conn = db.connect()
    try:
        assert conn.row_factory is sqlite3.Row
        assert conn.execute("pragma foreign_keys").fetchone()[0] == 1
        assert conn.execute("pragma journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("select primary_name from contacts").fetchall() == []
    finally:
        conn.close()


def test_init_db_creates_search_index_tables(tmp_data):
    db.init_db()
    with db.connect() as conn:
        tables = {
            row[0]
            for row in conn.execute("select name from sqlite_master where type in ('table','trigger')")
        }
        indexes = {
            row[0]
            for row in conn.execute("select name from sqlite_master where type='index'")
        }
    assert {"contacts", "messages", "facts", "settings", "messages_fts"} <= tables
    assert {"messages_ai", "messages_ad"} <= tables
    assert {
        "idx_messages_contact_ts",
        "idx_facts_contact_status",
        "idx_timeline_contact_ts",
    } <= indexes


def test_migration_adds_extract_tasks_mode_column(tmp_data):
    conn = sqlite3.connect(tmp_data / "contactvault.db")
    conn.executescript(
        """
        create table extract_tasks(
          id text primary key,
          contact_id integer not null,
          status text not null default 'queued'
        );
        """
    )
    conn.commit()
    conn.close()

    db.init_db()
    with db.connect() as conn:
        cols = _columns(conn, "extract_tasks")
    assert "mode" in cols