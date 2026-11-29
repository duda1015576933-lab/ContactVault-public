from __future__ import annotations

import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from app import config
from app.repo import contacts as rc
from app.repo import messages as rm
from app.repo import settings as rs
from app.repo import sources as srcs
from app.wechat import decrypt, reader, reader40, wcdb
from app.wechat.locator import WeChatAccount


@dataclass(frozen=True)
class ImportSummary:
    contacts: int
    messages: int
    skipped: int
    last_rowid: int


def _message_dbs(account: WeChatAccount) -> list[Path]:
    if account.version == "3.9":
        candidates = sorted((account.account_dir / "Msg" / "Multi").glob("MSG*.db"))
    else:
        candidates = sorted((account.account_dir / "db_storage" / "message").glob("message_*.db"))
    if not candidates:
        raise FileNotFoundError(f"找不到 {account.version} 的消息库文件")
    return candidates


def _decrypt_accounts(account: WeChatAccount, provider, workdir: Path) -> list[Path]:
    key = provider.get_key(account)
    results: list[Path] = []
    for source in _message_dbs(account):
        target = Path(workdir) / "decrypt" / account.account_dir.name / source.name
        results.append(decrypt.decrypt_copy(source, target, key, account.version))
    return results


def import_account(
    conn: sqlite3.Connection,
    account: WeChatAccount,
    provider,
    workdir: Path,
    dry_run: bool = False,
    repair_sender: bool = False,
) -> ImportSummary:
    if account.version == "4.0":
        return _import_40(conn, account, workdir, repair_sender=repair_sender)

    db_files = _decrypt_accounts(account, provider, workdir)

    by_username: dict[str, int] = {}
    created = 0
    for db_file in db_files:
        for item in reader.read_contacts(db_file, account.version):
            if item.username in by_username:
                continue
            existing = rc.find_contact_by_wechat_id(conn, item.username)
            if existing is None:
                contact_id = rc.create_contact(conn, item.display_name)
                rc.set_wechat_id(conn, contact_id, item.username)
                created += 1
            else:
                contact_id = existing
            by_username[item.username] = contact_id

    if dry_run:
        return ImportSummary(contacts=created, messages=0, skipped=0, last_rowid=0)

    source_id = srcs.get_or_create_source(conn, "wechat", str(account.account_dir))
    inserted = 0
    skipped = 0
    for db_file in db_files:
        key = f"wechat_last_rowid:{account.account_dir.name}:{db_file.name}"
        since = int(rs.get_setting(conn, key) or 0)
        for message in reader.read_messages(db_file, account.version, since):
            contact_id = by_username.get(message.talker)
            if contact_id is None or message.kind != "text":
                continue
            added, dup = rm.insert_messages(
                conn,
                contact_id,
                source_id,
                [(message.ts, "them" if not message.is_sender else "me", message.text)],
            )
            inserted += added
            skipped += dup
        rs.set_setting(conn, key, str(reader.max_rowid(db_file, account.version)))
    last = max((reader.max_rowid(f, account.version) for f in db_files), default=0)
    shutil.rmtree(Path(workdir) / "decrypt" / account.account_dir.name, ignore_errors=True)
    return ImportSummary(contacts=created, messages=inserted, skipped=skipped, last_rowid=last)


def _import_40(
    conn: sqlite3.Connection, account: WeChatAccount, workdir: Path, repair_sender: bool = False
) -> ImportSummary:
    db_storage = account.account_dir / "db_storage"
    root = Path(workdir) / "v4" / account.account_dir.name
    keys_file = root / "keys.json"
    decrypted = root / "decrypted"
    root.mkdir(parents=True, exist_ok=True)
    if not keys_file.exists():
        wcdb.scan_keys(db_storage, keys_file)
    if not (decrypted / "contact").exists():
        wcdb.decrypt_all(db_storage, decrypted, keys_file)

    contact_db = decrypted / "contact" / "contact.db"
    by_username: dict[str, int] = {}
    created = 0
    display_names: dict[str, str] = {}
    for item in reader40.read_contacts(contact_db):
        display_names[item.username] = item.display_name

    me = reader40.self_username(account.account_dir.name)
    source_id = srcs.get_or_create_source(conn, "wechat", str(account.account_dir))
    inserted = 0
    skipped = 0
    for msg_db in sorted(decrypted.glob("message/message_*.db")):
        if not reader40.message_tables(msg_db):
            continue
        index = reader40.build_index(contact_db, msg_db)
        senders = reader40.sender_map(msg_db)
        me = reader40.resolve_self_username(account.account_dir.name, senders)
        since: dict[str, int] = {}
        for table in reader40.message_tables(msg_db):
            key = f"wechat40_last_rowid:{account.account_dir.name}:{msg_db.name}:{table}"
            since[table] = 0 if repair_sender else int(rs.get_setting(conn, key) or 0)
        messages, marks = reader40.read_messages(msg_db, index, senders, me=me, since=since)
        grouped: dict[str, list[tuple[str, str, str]]] = {}
        for message in messages:
            if message.kind != "text" or reader40.is_skipped(message.talker):
                continue
            grouped.setdefault(message.talker, []).append(
                (message.ts, "me" if message.is_sender else "them", message.text)
            )
        for talker, rows in grouped.items():
            contact_id = by_username.get(talker)
            if contact_id is None:
                found = rc.find_contact_by_wechat_id(conn, talker)
                if found is None:
                    display = display_names.get(talker) or talker
                    contact_id = rc.create_contact(conn, display)
                    rc.set_wechat_id(conn, contact_id, talker)
                    created += 1
                else:
                    contact_id = found
                by_username[talker] = contact_id
            added, dup = rm.upsert_messages(conn, contact_id, source_id, rows) if repair_sender else rm.insert_messages(conn, contact_id, source_id, rows)
            inserted += added
            skipped += dup
        for table, mark in marks.items():
            rs.set_setting(
                conn,
                f"wechat40_last_rowid:{account.account_dir.name}:{msg_db.name}:{table}",
                str(mark),
            )

    shutil.rmtree(root, ignore_errors=True)
    return ImportSummary(contacts=created, messages=inserted, skipped=skipped, last_rowid=0)


def default_workdir() -> Path:
    path = config.data_dir() / "work"
    path.mkdir(parents=True, exist_ok=True)
    return path