from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


class UnsupportedSchema(Exception):
    pass


@dataclass(frozen=True)
class WeChatContact:
    username: str
    display_name: str


@dataclass(frozen=True)
class WeChatMessage:
    talker: str
    is_sender: bool
    ts: str
    kind: str
    text: str


SKIP_PREFIXES = ("@chatroom", "gh_")

TYPE_MAP = {"1": "text", "34": "voice"}


def _open(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r["name"] for r in conn.execute("select name from sqlite_master where type='table'")}


def _require_v39(conn: sqlite3.Connection) -> None:
    tables = _tables(conn)
    if not {"Contact", "MSG"} <= tables:
        raise UnsupportedSchema("当前微信版本的消息库未适配，请改用文件导入")


def read_contacts(db_path: Path, version: str) -> list[WeChatContact]:
    conn = _open(db_path)
    try:
        _require_v39(conn)
        rows = conn.execute("select UserName, NickName, Remark from Contact").fetchall()
        result = []
        for row in rows:
            username = row["UserName"] or ""
            if username.startswith(SKIP_PREFIXES):
                continue
            result.append(
                WeChatContact(username=username, display_name=row["Remark"] or row["NickName"] or username)
            )
        return result
    finally:
        conn.close()


def read_messages(db_path: Path, version: str, since_rowid: int = 0) -> list[WeChatMessage]:
    conn = _open(db_path)
    try:
        _require_v39(conn)
        rows = conn.execute(
            "select localId, StrTalker, IsSender, CreateTime, StrContent, Type from MSG"
            " where localId > ? order by localId",
            (since_rowid,),
        ).fetchall()
        result = []
        for row in rows:
            talker = row["StrTalker"] or ""
            if talker.startswith(SKIP_PREFIXES):
                continue
            ts = datetime.fromtimestamp(int(row["CreateTime"] or 0)).isoformat(timespec="seconds")
            result.append(
                WeChatMessage(
                    talker=talker,
                    is_sender=bool(row["IsSender"]),
                    ts=ts,
                    kind=TYPE_MAP.get(str(row["Type"]), "other"),
                    text=row["StrContent"] or "",
                )
            )
        return result
    finally:
        conn.close()


def max_rowid(db_path: Path, version: str) -> int:
    conn = _open(db_path)
    try:
        _require_v39(conn)
        row = conn.execute("select coalesce(max(localId), 0) as m from MSG").fetchone()
        return int(row["m"])
    finally:
        conn.close()