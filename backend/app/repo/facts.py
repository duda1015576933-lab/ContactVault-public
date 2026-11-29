from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from app.extract import fields as fmeta

_FIELD_ORDER = {name: index for index, name in enumerate(fmeta.FIELDS)}


def _deadline(observed_at: str, field: str) -> str | None:
    ttl = fmeta.ttl_of(field)
    if not ttl:
        return None
    return (datetime.fromisoformat(observed_at) + timedelta(days=ttl)).isoformat(
        timespec="seconds"
    )


def insert_fact(
    conn: sqlite3.Connection,
    contact_id: int,
    field: str,
    value: str,
    confidence: float,
    quote: str,
    observed_at: str,
    status: str,
    source_id: int | None = None,
) -> int | None:
    cutoff = (datetime.fromisoformat(observed_at) - timedelta(days=30)).isoformat(timespec="seconds")
    dup = conn.execute(
        "select id from facts where contact_id = ? and field = ? and value = ?"
        " and coalesce(observed_at, '') >= ?",
        (contact_id, field, value, cutoff),
    ).fetchone()
    if dup:
        return None
    cur = conn.execute(
        "insert into facts(contact_id, field, value, confidence, source_type, source_id,"
        " quote, observed_at, status, created_at, valid_until)"
        " values (?, ?, ?, ?, 'chat', ?, ?, ?, ?, ?, ?)",
        (
            contact_id,
            field,
            value,
            confidence,
            source_id,
            quote,
            observed_at,
            status,
            datetime.now().isoformat(timespec="seconds"),
            _deadline(observed_at, field),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_facts(conn: sqlite3.Connection, contact_id: int, status: str | None = None) -> list[dict]:
    sql = "select * from facts where contact_id = ?"
    params: list[object] = [contact_id]
    if status:
        sql += " and status = ?"
        params.append(status)
    sql += " order by coalesce(observed_at, '') desc, id desc"
    return [dict(r) for r in conn.execute(sql, params)]


def grouped_current(conn: sqlite3.Connection, contact_id: int) -> dict:
    """按模块 → 字段归拢当前仍然有效的事实，每个字段给出最新一条与历史条数。"""
    rows = list_facts(conn, contact_id, status="active")
    now = datetime.now().isoformat(timespec="seconds")
    bucket: dict[str, dict[str, list[dict]]] = {}
    expired: dict[str, int] = {}
    for row in rows:
        field = row["field"]
        until = row.get("valid_until")
        if until and until < now:
            expired[field] = expired.get(field, 0) + 1
            continue
        module = fmeta.module_of(field)
        bucket.setdefault(module, {}).setdefault(field, []).append(row)

    order = fmeta.MODULE_ORDER + [
        module for module in bucket if module not in fmeta.MODULE_ORDER
    ]
    modules = []
    for module in order:
        fields = bucket.get(module)
        if not fields:
            continue
        entries = []
        for field, items in fields.items():
            latest = dict(items[0])
            latest["module"] = module
            latest["volatility"] = fmeta.FIELD_META.get(field, {}).get("volatility", "")
            latest["history_count"] = len(items) - 1
            latest["expired_count"] = expired.get(field, 0)
            latest["history"] = [
                {
                    "id": item["id"],
                    "value": item["value"],
                    "observed_at": item["observed_at"],
                    "quote": item["quote"],
                }
                for item in items[1:6]
            ]
            entries.append(latest)
        entries.sort(key=lambda item: _FIELD_ORDER.get(item["field"], 999))
        modules.append({"module": module, "fields": entries})
    return {
        "modules": modules,
        "total": sum(len(items) for fields in bucket.values() for items in fields.values()),
        "expired_total": sum(expired.values()),
    }


def reject_unknown_fields(conn: sqlite3.Connection, contact_id: int | None = None) -> int:
    """把旧版字段（已从词典移除）的待确认事实一次性驳回。"""
    known = list(fmeta.FIELDS)
    placeholders = ",".join("?" for _ in known)
    sql = (
        "update facts set status = 'rejected' where status = 'pending'"
        f" and field not in ({placeholders})"
    )
    params: list[object] = [*known]
    if contact_id is not None:
        sql += " and contact_id = ?"
        params.append(contact_id)
    cur = conn.execute(sql, params)
    conn.commit()
    return cur.rowcount


def set_status(conn: sqlite3.Connection, fact_id: int, status: str) -> bool:
    cur = conn.execute("update facts set status = ? where id = ?", (status, fact_id))
    conn.commit()
    return cur.rowcount > 0

def pending_groups(conn: sqlite3.Connection, contact_id: int) -> list[dict]:
    """待确认事实按字段聚合；同一字段可以逐条采用，不需要互相排斥。"""
    rows = list_facts(conn, contact_id, status="pending")
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["field"], []).append(row)
    out = []
    for field, items in grouped.items():
        items.sort(key=lambda r: (-r["confidence"], r.get("observed_at") or ""))
        out.append(
            {
                "field": field,
                "module": fmeta.module_of(field),
                "known": field in fmeta.FIELD_META,
                "count": len(items),
                "candidates": [
                    {
                        "id": item["id"],
                        "value": item["value"],
                        "confidence": item["confidence"],
                        "quote": item["quote"],
                        "observed_at": item["observed_at"],
                    }
                    for item in items
                ],
            }
        )
    out.sort(key=lambda g: (_FIELD_ORDER.get(g["field"], 999), -g["count"]))
    return out


def set_status_many(conn: sqlite3.Connection, ids: list[int], status: str) -> int:
    if not ids:
        return 0
    placeholders = ",".join("?" for _ in ids)
    cur = conn.execute(
        f"update facts set status = ? where id in ({placeholders})", [status, *ids]
    )
    conn.commit()
    return cur.rowcount


def update_fact(
    conn: sqlite3.Connection,
    fact_id: int,
    value: str | None = None,
    status: str | None = None,
) -> bool:
    sets = []
    params: list[object] = []
    if value is not None:
        sets.append("value = ?")
        params.append(value)
    if status is not None:
        sets.append("status = ?")
        params.append(status)
    if not sets:
        return False
    params.append(fact_id)
    cur = conn.execute("update facts set " + ", ".join(sets) + " where id = ?", params)
    conn.commit()
    return cur.rowcount > 0
