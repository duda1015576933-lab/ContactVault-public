from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterable

from app.models import Message, message_from_row


def message_sha1(ts: str, text: str) -> str:
    return hashlib.sha1(f"{ts}\x1f{text}".encode("utf-8")).hexdigest()


def insert_messages(
    conn: sqlite3.Connection,
    contact_id: int,
    source_id: int,
    rows: Iterable[tuple[str, str, str]],
) -> tuple[int, int]:
    count = 0
    inserted = 0
    for ts, sender, text in rows:
        count += 1
        cur = conn.execute(
            "insert or ignore into messages(contact_id, source_id, ts, sender, text, sha1)"
            " values (?, ?, ?, ?, ?, ?)",
            (contact_id, source_id, ts, sender, text, message_sha1(ts, text)),
        )
        inserted += cur.rowcount
    conn.commit()
    return inserted, count - inserted


def upsert_messages(
    conn: sqlite3.Connection,
    contact_id: int,
    source_id: int,
    rows: Iterable[tuple[str, str, str]],
) -> tuple[int, int]:
    """重新导入时修正已有消息的 sender（方向的修复路径）。

    返回 (affected, 0)；affected 包含新增与更新，调用方只用于展示。
    """
    affected = 0
    for ts, sender, text in rows:
        cur = conn.execute(
            "insert into messages(contact_id, source_id, ts, sender, text, sha1)"
            " values (?, ?, ?, ?, ?, ?)"
            " on conflict(contact_id, sha1) do update set sender = excluded.sender",
            (contact_id, source_id, ts, sender, text, message_sha1(ts, text)),
        )
        affected += cur.rowcount
    conn.commit()
    return affected, 0


def list_messages(
    conn: sqlite3.Connection,
    contact_id: int,
    limit: int = 100,
    offset: int = 0,
) -> list[Message]:
    sql = "select * from messages where contact_id = ?"
    params: list[object] = [contact_id]
    sql += " order by ts desc, id desc limit ? offset ?"
    params.extend([limit, offset])
    return [message_from_row(r) for r in conn.execute(sql, params)]


def messages_around(
    conn: sqlite3.Connection, contact_id: int, around_id: int, limit: int = 50
) -> list[Message]:
    """取某条消息前后各一半，供搜索「查看原消息」定位。"""
    anchor = conn.execute(
        "select ts, id from messages where id = ? and contact_id = ?",
        (around_id, contact_id),
    ).fetchone()
    if anchor is None:
        return []
    half = max(5, limit // 2)
    newer = [
        message_from_row(r)
        for r in conn.execute(
            "select * from messages where contact_id = ?"
            " and (ts > ? or (ts = ? and id > ?)) order by ts asc, id asc limit ?",
            (contact_id, anchor["ts"], anchor["ts"], anchor["id"], half),
        )
    ]
    older = [
        message_from_row(r)
        for r in conn.execute(
            "select * from messages where contact_id = ?"
            " and (ts < ? or (ts = ? and id <= ?)) order by ts desc, id desc limit ?",
            (contact_id, anchor["ts"], anchor["ts"], anchor["id"], limit - len(newer)),
        )
    ]
    return list(reversed(older)) + newer