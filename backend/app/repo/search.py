from __future__ import annotations

import sqlite3


def _fts_query(q: str) -> str:
    escaped = q.replace('"', '""')
    return f'"{escaped}"'


def search_messages(
    conn: sqlite3.Connection,
    q: str,
    contact_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
    from_ts: str | None = None,
    to_ts: str | None = None,
    sort: str = "recent",
) -> list[dict]:
    fts = len(q.strip()) >= 3
    params: list[object] = []
    if fts:
        sql = (
            "select m.id as message_id, m.contact_id, c.primary_name as contact_name,"
            " m.ts, m.text from messages_fts f"
            " join messages m on m.id = f.message_id"
            " join contacts c on c.id = m.contact_id"
            " where messages_fts match ?"
        )
        params.append(_fts_query(q))
    else:
        sql = (
            "select m.id as message_id, m.contact_id, c.primary_name as contact_name,"
            " m.ts, m.text from messages m"
            " join contacts c on c.id = m.contact_id"
            " where m.text like ?"
        )
        params.append(f"%{q}%")
    if contact_id is not None:
        sql += " and m.contact_id = ?"
        params.append(contact_id)
    if from_ts:
        sql += " and m.ts >= ?"
        params.append(from_ts)
    if to_ts:
        sql += " and m.ts <= ?"
        params.append(to_ts + "T23:59:59")
    if fts and sort == "relevance":
        sql += " order by bm25(f), m.ts desc limit ? offset ?"
    else:
        sql += " order by m.ts desc, m.id desc limit ? offset ?"
    params.extend([limit, offset])
    return [dict(r) for r in conn.execute(sql, params)]


def count_messages_and_contacts(
    conn: sqlite3.Connection,
    q: str,
    contact_id: int | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
) -> tuple[int, int]:
    """一次查询同时返回命中消息数与去重联系人数，避免两字词 LIKE 扫两遍。"""
    params: list[object] = []
    if len(q.strip()) >= 3:
        sql = (
            "select count(*) as n, count(distinct m.contact_id) as c from messages_fts f"
            " join messages m on m.id = f.message_id where messages_fts match ?"
        )
        params.append(_fts_query(q))
    else:
        sql = (
            "select count(*) as n, count(distinct m.contact_id) as c"
            " from messages m where m.text like ?"
        )
        params.append(f"%{q}%")
    if contact_id is not None:
        sql += " and m.contact_id = ?"
        params.append(contact_id)
    if from_ts:
        sql += " and m.ts >= ?"
        params.append(from_ts)
    if to_ts:
        sql += " and m.ts <= ?"
        params.append(to_ts + "T23:59:59")
    row = conn.execute(sql, params).fetchone()
    return int(row["n"]), int(row["c"])


def count_contacts(
    conn: sqlite3.Connection,
    q: str,
    contact_id: int | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
) -> int:
    """本次命中的联系人总数（全量，不是当前页）。"""
    params: list[object] = []
    if len(q.strip()) >= 3:
        sql = (
            "select count(distinct m.contact_id) as n from messages_fts f"
            " join messages m on m.id = f.message_id where messages_fts match ?"
        )
        params.append(_fts_query(q))
    else:
        sql = "select count(distinct m.contact_id) as n from messages m where m.text like ?"
        params.append(f"%{q}%")
    if contact_id is not None:
        sql += " and m.contact_id = ?"
        params.append(contact_id)
    if from_ts:
        sql += " and m.ts >= ?"
        params.append(from_ts)
    if to_ts:
        sql += " and m.ts <= ?"
        params.append(to_ts + "T23:59:59")
    return int(conn.execute(sql, params).fetchone()["n"])

def count_messages(
    conn: sqlite3.Connection,
    q: str,
    contact_id: int | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
) -> int:
    params: list[object] = []
    if len(q.strip()) >= 3:
        sql = (
            "select count(*) as n from messages_fts f"
            " join messages m on m.id = f.message_id where messages_fts match ?"
        )
        params.append(_fts_query(q))
    else:
        sql = "select count(*) as n from messages m where m.text like ?"
        params.append(f"%{q}%")
    if contact_id is not None:
        sql += " and m.contact_id = ?"
        params.append(contact_id)
    if from_ts:
        sql += " and m.ts >= ?"
        params.append(from_ts)
    if to_ts:
        sql += " and m.ts <= ?"
        params.append(to_ts + "T23:59:59")
    return int(conn.execute(sql, params).fetchone()["n"])


def search_facts(
    conn: sqlite3.Connection,
    q: str,
    field: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[dict]:
    sql = (
        "select f.id, f.contact_id, c.primary_name as contact_name, f.field, f.value,"
        " f.quote, f.observed_at, f.confidence from facts f"
        " join contacts c on c.id = f.contact_id"
        " where f.status = 'active'"
    )
    params: list[object] = []
    if q.strip():
        sql += " and (f.value like ? or f.quote like ?)"
        params.extend([f"%{q}%", f"%{q}%"])
    if field:
        sql += " and f.field = ?"
        params.append(field)
    sql += " order by coalesce(f.observed_at, '') desc, f.id desc limit ? offset ?"
    params.extend([limit, offset])
    return [dict(row) for row in conn.execute(sql, params)]


def count_facts(conn: sqlite3.Connection, q: str, field: str | None = None) -> int:
    sql = "select count(*) as n from facts f where f.status = 'active'"
    params: list[object] = []
    if q.strip():
        sql += " and (f.value like ? or f.quote like ?)"
        params.extend([f"%{q}%", f"%{q}%"])
    if field:
        sql += " and f.field = ?"
        params.append(field)
    return int(conn.execute(sql, params).fetchone()["n"])
