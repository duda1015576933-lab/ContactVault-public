from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SKIP_PREFIXES = ("@chatroom", "gh_")
SERVICE_USERNAMES = {
    "masssendapp",
    "weixin",
    "fmessage",
    "medianote",
    "floatbottle",
    "qqmail",
    "tmessage",
    "notifymessage",
    "officialaccounts",
    "weibo",
}


def is_skipped(username: str) -> bool:
    lowered = username.lower()
    return (
        username.startswith("gh_")
        or username.endswith("@chatroom")
        or lowered in SERVICE_USERNAMES
    )
TYPE_MAP = {1: "text", 3: "image", 34: "voice", 43: "video", 47: "sticker", 49: "app"}


@dataclass(frozen=True)
class Contact4:
    username: str
    display_name: str


@dataclass(frozen=True)
class Message4:
    talker: str
    is_sender: bool
    ts: str
    kind: str
    text: str


def _open(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def table_suffix(username: str) -> str:
    return hashlib.md5(username.encode("utf-8")).hexdigest()


def self_username(account_dir_name: str) -> str:
    """账号目录形如 wxid_xxx_a5ae，末段是 4 位十六进制后缀。

    不能直接 split("_")[0]，因为 wxid 本身就带下划线（wxid_xxx），
    否则会把 me 截成 "wxid"，导致所有消息都被判成对方。
    """
    name = (account_dir_name or "").strip()
    if "_" in name:
        head, tail = name.rsplit("_", 1)
        if 4 <= len(tail) <= 8 and all(ch in "0123456789abcdefABCDEF" for ch in tail):
            return head
    return name


def resolve_self_username(account_dir_name: str, senders: dict[int, str]) -> str:
    """优先用 Name2Id 里真实存在的 wxid 匹配账号目录，匹配不到再退回目录名。"""
    known = {name for name in senders.values() if name}
    if account_dir_name in known:
        return account_dir_name
    matches = [name for name in known if account_dir_name.startswith(f"{name}_")]
    if matches:
        return max(matches, key=len)
    return self_username(account_dir_name)


def read_contacts(contact_db: Path) -> list[Contact4]:
    conn = _open(contact_db)
    try:
        rows = conn.execute(
            "select username, remark, nick_name from contact where ifnull(delete_flag, 0) = 0"
        ).fetchall()
        result = []
        for row in rows:
            username = row["username"] or ""
            if not username or is_skipped(username):
                continue
            display = row["remark"] or row["nick_name"] or username
            result.append(Contact4(username=username, display_name=display))
        return result
    finally:
        conn.close()


def build_index(contact_db: Path, message_db: Path) -> dict[str, str]:
    index: dict[str, str] = {}
    conn = _open(contact_db)
    try:
        for row in conn.execute("select username from contact"):
            username = row["username"] or ""
            if username:
                index[table_suffix(username)] = username
    finally:
        conn.close()
    conn = _open(message_db)
    try:
        tables = {row["name"] for row in conn.execute("select name from sqlite_master where type='table'")}
        if "Name2Id" in tables:
            cols = [c[1] for c in conn.execute('pragma table_info("Name2Id")')]
            name_col = "user_name" if "user_name" in cols else ("username" if "username" in cols else None)
            if name_col:
                for row in conn.execute(f'select "{name_col}" as name from Name2Id'):
                    username = row["name"] or ""
                    if username:
                        index[table_suffix(username)] = username
    finally:
        conn.close()
    return index


def sender_map(message_db: Path) -> dict[int, str]:
    conn = _open(message_db)
    try:
        tables = {row["name"] for row in conn.execute("select name from sqlite_master where type='table'")}
        if "Name2Id" not in tables:
            return {}
        cols = [c[1] for c in conn.execute('pragma table_info("Name2Id")')]
        name_col = "user_name" if "user_name" in cols else ("username" if "username" in cols else None)
        if name_col is None:
            return {}
        rows = conn.execute(f'select rowid, "{name_col}" as name from Name2Id').fetchall()
        return {int(row["rowid"]): row["name"] or "" for row in rows}
    finally:
        conn.close()


def message_tables(message_db: Path) -> list[str]:
    conn = _open(message_db)
    try:
        return [
            row["name"]
            for row in conn.execute(
                "select name from sqlite_master where type='table' and name like 'Msg\\_%' escape '\\'"
            )
        ]
    finally:
        conn.close()


ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def _decode_content(content: object) -> str:
    """解码微信 4.0 message_content，支持 zstd 压缩字节流；损坏时安静降级为空串。"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, (bytes, bytearray)):
        raw = bytes(content)
        if raw.startswith(ZSTD_MAGIC):
            try:
                import zstandard

                decompressor = zstandard.ZstdDecompressor()
                try:
                    raw = decompressor.decompress(raw)
                except zstandard.ZstdError:
                    with decompressor.stream_reader(raw) as reader:
                        raw = reader.read()
            except Exception:  # noqa: BLE001 - 损坏压缩块不阻断整批导入
                return ""
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("utf-8", errors="ignore")
    return str(content)


def read_messages(
    message_db: Path,
    index: dict[str, str],
    senders: dict[int, str],
    me: str,
    since: dict[str, int] | None = None,
) -> tuple[list[Message4], dict[str, int]]:
    conn = _open(message_db)
    since = since or {}
    result: list[Message4] = []
    marks: dict[str, int] = {}
    try:
        for table in message_tables(message_db):
            suffix = table[len("Msg_") :]
            talker = index.get(suffix)
            if not talker or is_skipped(talker):
                continue
            low = int(since.get(table, 0))
            rows = conn.execute(
                f'select local_id, local_type, real_sender_id, create_time, message_content'
                f' from "{table}" where local_id > ? order by local_id',
                (low,),
            ).fetchall()
            for row in rows:
                raw_type = int(row["local_type"] or 0) & 0xFF
                sender = senders.get(int(row["real_sender_id"] or 0), "")
                content = _decode_content(row["message_content"])
                result.append(
                    Message4(
                        talker=talker,
                        is_sender=sender == me,
                        ts=datetime.fromtimestamp(int(row["create_time"] or 0)).isoformat(
                            timespec="seconds"
                        ),
                        kind=TYPE_MAP.get(raw_type, "other"),
                        text=content,
                    )
                )
            marks[table] = int(rows[-1]["local_id"]) if rows else low
        return result, marks
    finally:
        conn.close()