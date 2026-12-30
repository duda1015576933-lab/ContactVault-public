import sqlite3
import time
from datetime import datetime, timedelta

from app import config

SCHEMA = """
create table if not exists contacts(
  id integer primary key,
  primary_name text not null,
  aliases_json text not null default '[]',
  wechat_id text,
  tags_json text not null default '[]',
  follow_cycle_days integer,
  last_contact_at text,
  next_due_at text,
  summary text,
  relation text not null default 'other',
  relation_source text not null default 'default',
  archived integer not null default 0,
  created_at text not null,
  updated_at text not null
);

create table if not exists sources(
  id integer primary key,
  kind text not null,
  path text not null,
  imported_at text not null,
  meta_json text not null default '{}'
);

create table if not exists messages(
  id integer primary key,
  contact_id integer not null references contacts(id) on delete cascade,
  source_id integer not null references sources(id),
  ts text not null,
  sender text not null,
  text text not null,
  sha1 text not null,
  unique(contact_id, sha1)
);

create table if not exists facts(
  id integer primary key,
  contact_id integer not null references contacts(id) on delete cascade,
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

create table if not exists extract_tasks(
  id text primary key,
  contact_id integer not null,
  status text not null default 'queued',
  total integer not null default 0,
  done integer not null default 0,
  inserted integer not null default 0,
  pending integer not null default 0,
  dropped integer not null default 0,
  messages integer not null default 0,
  error text,
  started_at text,
  finished_at text,
  since text,
  batch_limit integer,
  provider text,
  full integer not null default 0,
  cancel_requested integer not null default 0,
  mode text not null default 'full'
);

create table if not exists timeline_events(
  id integer primary key,
  contact_id integer not null references contacts(id) on delete cascade,
  ts text not null,
  kind text not null,
  title text,
  detail text,
  source_id integer
);

create table if not exists followups(
  id integer primary key,
  contact_id integer not null references contacts(id) on delete cascade,
  planned_at text not null,
  done_at text,
  channel text,
  note text
);

create table if not exists settings(
  key text primary key,
  value_json text not null
);

create table if not exists import_runs(
  id integer primary key,
  source_id integer,
  started_at text not null,
  finished_at text,
  inserted integer not null default 0,
  skipped integer not null default 0,
  error text
);

create index if not exists idx_messages_contact on messages(contact_id, id);
create index if not exists idx_messages_contact_ts on messages(contact_id, ts, id);
create index if not exists idx_facts_contact_status on facts(contact_id, status, observed_at);
create index if not exists idx_timeline_contact_ts on timeline_events(contact_id, ts);

create virtual table if not exists messages_fts using fts5(
  text,
  contact_id unindexed,
  message_id unindexed,
  tokenize='trigram'
);

create trigger if not exists messages_ai after insert on messages begin
  insert into messages_fts(text, contact_id, message_id)
  values (new.text, new.contact_id, new.id);
end;

create trigger if not exists messages_ad after delete on messages begin
  delete from messages_fts where message_id = old.id;
end;
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.db_path(), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("pragma foreign_keys=on")
    conn.execute("pragma busy_timeout=15000")
    # 切换 journal_mode 需要短暂的独占锁；后台抽取线程刚提交时可能撞上。
    for attempt in range(5):
        try:
            conn.execute("pragma journal_mode=wal")
            break
        except sqlite3.OperationalError:
            if attempt == 4:
                conn.close()
                raise
            time.sleep(0.1)
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.commit()
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    """给老库补列：facts.valid_until 记录易变事实的过期时间。"""
    columns = {row["name"] for row in conn.execute("pragma table_info(facts)")}
    contact_columns = {row["name"] for row in conn.execute("pragma table_info(contacts)")}
    if "extracted_until" not in contact_columns:
        conn.execute("alter table contacts add column extracted_until text")
    if "is_starred" not in contact_columns:
        conn.execute("alter table contacts add column is_starred integer not null default 0")
    if "extracted_until_id" not in contact_columns:
        conn.execute("alter table contacts add column extracted_until_id integer")
    if "quiet_snooze_until" not in contact_columns:
        conn.execute("alter table contacts add column quiet_snooze_until text")
    if "last_contact_source" not in contact_columns:
        conn.execute("alter table contacts add column last_contact_source text")
    if "is_demo" not in contact_columns:
        conn.execute("alter table contacts add column is_demo integer not null default 0")
    if "tier" not in contact_columns:
        conn.execute("alter table contacts add column tier text not null default 'unknown'")
        from app.repo.contacts import guess_tier

        for row in conn.execute("select id, primary_name from contacts").fetchall():
            conn.execute(
                "update contacts set tier = ? where id = ?",
                (guess_tier(row["primary_name"]), row["id"]),
            )
    if "relation" not in contact_columns:
        conn.execute("alter table contacts add column relation text not null default 'other'")
    if "relation_source" not in contact_columns:
        conn.execute(
            "alter table contacts add column relation_source text not null default 'default'"
        )

    if "valid_until" not in columns:
        conn.execute("alter table facts add column valid_until text")
    task_columns = {
        row["name"] for row in conn.execute("pragma table_info(extract_tasks)")
    }
    if task_columns and "mode" not in task_columns:
        conn.execute(
            "alter table extract_tasks add column mode text not null default 'full'"
        )
    msg_columns = {row["name"] for row in conn.execute("pragma table_info(messages)")}
    if msg_columns:
        conn.execute(
            "create index if not exists idx_messages_contact_ts"
            " on messages(contact_id, ts, id)"
        )
    if columns:
        conn.execute(
            "create index if not exists idx_facts_contact_status"
            " on facts(contact_id, status, observed_at)"
        )
    timeline_columns = {
        row["name"] for row in conn.execute("pragma table_info(timeline_events)")
    }
    if timeline_columns:
        conn.execute(
            "create index if not exists idx_timeline_contact_ts"
            " on timeline_events(contact_id, ts)"
        )
    _backfill_valid_until(conn)


def _backfill_valid_until(conn: sqlite3.Connection) -> None:
    """老库里的短期状态没有过期时间，按字段 TTL 补一次。"""
    from app.extract import fields as fmeta

    rows = conn.execute(
        "select id, field, observed_at from facts"
        " where valid_until is null and observed_at is not null"
    ).fetchall()
    for row in rows:
        ttl = fmeta.ttl_of(row["field"])
        if not ttl:
            continue
        until = (
            datetime.fromisoformat(row["observed_at"]) + timedelta(days=ttl)
        ).isoformat(timespec="seconds")
        conn.execute("update facts set valid_until = ? where id = ?", (until, row["id"]))