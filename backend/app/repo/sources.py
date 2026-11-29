from __future__ import annotations

import json
import sqlite3
from datetime import datetime


def create_source(
    conn: sqlite3.Connection, kind: str, path: str, meta: dict | None = None
) -> int:
    cur = conn.execute(
        "insert into sources(kind, path, imported_at, meta_json) values (?, ?, ?, ?)",
        (
            kind,
            path,
            datetime.now().isoformat(timespec="seconds"),
            json.dumps(meta or {}, ensure_ascii=False),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def get_or_create_source(
    conn: sqlite3.Connection, kind: str, path: str, meta: dict | None = None
) -> int:
    row = conn.execute(
        "select id from sources where kind = ? and path = ? order by id limit 1",
        (kind, path),
    ).fetchone()
    if row:
        return int(row["id"])
    return create_source(conn, kind, path, meta)