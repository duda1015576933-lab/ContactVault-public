from __future__ import annotations

import sqlite3
from datetime import datetime


def add_note(
    conn: sqlite3.Connection, contact_id: int, text: str, ts: str | None = None
) -> int:
    cur = conn.execute(
        "insert into timeline_events(contact_id, ts, kind, title, detail)"
        " values (?, ?, 'note', ?, ?)",
        (
            contact_id,
            ts or datetime.now().isoformat(timespec="seconds"),
            "手动记录",
            text,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)

def list_events(conn: sqlite3.Connection, contact_id: int, limit: int = 100) -> list[dict]:
    """档案上的事件：手动记录、接触记录。按时间倒序。"""
    rows = conn.execute(
        "select id, ts, kind, title, detail from timeline_events"
        " where contact_id = ? order by ts desc, id desc limit ?",
        (contact_id, limit),
    )
    return [dict(row) for row in rows]
