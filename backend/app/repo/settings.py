from __future__ import annotations

import base64
import sqlite3

from app import security


def get_setting(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("select value_json from settings where key = ?", (key,)).fetchone()
    return row["value_json"] if row else None


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "insert into settings(key, value_json) values (?, ?)"
        " on conflict(key) do update set value_json = excluded.value_json",
        (key, value),
    )
    conn.commit()


def set_secret(conn: sqlite3.Connection, key: str, plaintext: str) -> None:
    blob = security.protect(plaintext.encode("utf-8"))
    set_setting(conn, key, "dpapi:" + base64.b64encode(blob).decode("ascii"))


def get_secret(conn: sqlite3.Connection, key: str) -> str | None:
    raw = get_setting(conn, key)
    if raw is None:
        return None
    if not raw.startswith("dpapi:"):
        return raw
    blob = base64.b64decode(raw[len("dpapi:") :])
    return security.unprotect(blob).decode("utf-8")