from __future__ import annotations

import atexit
import logging
import os
import shutil
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app import config
from app.repo import contacts as rc
from app.repo import messages as rm
from app.repo import settings as rs
from app.repo import sources as srcs
from app.wechat import decrypt, reader, reader40, wcdb
from app.wechat.locator import WeChatAccount

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ImportSummary:
    contacts: int
    messages: int
    skipped: int
    last_rowid: int


class ImportCancelled(Exception):
    """用户主动取消微信导入任务。"""


ProgressCallback = Callable[[str, int, int], bool]


def _notify(
    progress: ProgressCallback | None, stage: str, done: int = 0, total: int = 0
) -> None:
    if progress is not None and progress(stage, done, total) is False:
        raise ImportCancelled("已取消微信导入")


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


def _cleanup_decrypt_dir(path: Path) -> None:
    """删除 3.9 解密副本目录；删除失败只告警，不阻断导入结果。

    先正常删除，失败（Windows 上常见句柄未释放）记录路径后按 ignore_errors
    兜底重试；日志与异常都不得包含文件内容。
    """
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        # 解密目录尚未产生（例如 _decrypt_accounts 一开始就抛错），无需清理
        logger.debug("解密目录不存在，无需清理：%s", path)
    except OSError:
        logger.warning("解密目录清理失败：%s", path)
        shutil.rmtree(path, ignore_errors=True)


def import_account(
    conn: sqlite3.Connection,
    account: WeChatAccount,
    provider,
    workdir: Path,
    dry_run: bool = False,
    repair_sender: bool = False,
    progress: ProgressCallback | None = None,
) -> ImportSummary:
    if account.version == "4.0":
        return _import_40(
            conn, account, workdir, repair_sender=repair_sender, progress=progress
        )

    decrypt_dir = Path(workdir) / "decrypt" / account.account_dir.name
    try:
        _notify(progress, "decrypting", 0, 0)
        db_files = _decrypt_accounts(account, provider, workdir)

        by_username: dict[str, int] = {}
        created = 0
        total_dbs = len(db_files)
        _notify(progress, "reading_contacts", 0, total_dbs)
        for idx, db_file in enumerate(db_files, 1):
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
            _notify(progress, "reading_contacts", idx, total_dbs)

        if dry_run:
            return ImportSummary(contacts=created, messages=0, skipped=0, last_rowid=0)

        source_id = srcs.get_or_create_source(conn, "wechat", str(account.account_dir))
        inserted = 0
        skipped = 0
        _notify(progress, "reading_messages", 0, total_dbs)
        for idx, db_file in enumerate(db_files, 1):
            _notify(progress, "reading_messages", idx - 1, total_dbs)
            key = f"wechat_last_rowid:{account.account_dir.name}:{db_file.name}"
            since = int(rs.get_setting(conn, key) or 0)
            for msg_idx, message in enumerate(reader.read_messages(db_file, account.version, since), 1):
                if msg_idx % 500 == 0:
                    _notify(progress, "reading_messages", idx - 1, total_dbs)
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
            _notify(progress, "reading_messages", idx, total_dbs)
        last = max((reader.max_rowid(f, account.version) for f in db_files), default=0)
        _notify(progress, "done", total_dbs, total_dbs)
        return ImportSummary(contacts=created, messages=inserted, skipped=skipped, last_rowid=last)
    finally:
        # dry_run 的语义是保留解密结果供用户预览，其余成功/异常/取消路径一律清理明文副本
        if not dry_run:
            _cleanup_decrypt_dir(decrypt_dir)


def _import_40(
    conn: sqlite3.Connection,
    account: WeChatAccount,
    workdir: Path,
    repair_sender: bool = False,
    progress: ProgressCallback | None = None,
) -> ImportSummary:
    db_storage = account.account_dir / "db_storage"
    root = Path(workdir) / "v4" / account.account_dir.name
    # 文件名带 pid + 时间戳：强杀后残留文件不会与下一次运行的同名文件混淆，
    # 也让「启动清扫」能识别出孤儿。
    keys_file = root / f"keys-{os.getpid()}-{int(time.time())}.json"
    decrypted = root / "decrypted"
    root.mkdir(parents=True, exist_ok=True)
    failed = False
    try:
        # 不复用上一轮遗留的密钥文件：否则 scan 前的 exists 判断会静默跳过扫描，
        # 既可能读到过期密钥，也会让上次失败导入留下的明文密钥继续留在磁盘上。
        # 兼容旧命名 keys.json 与本轮的 keys-<pid>-<ts>.json。
        for stale in root.glob("keys*.json"):
            stale.unlink(missing_ok=True)
        _notify(progress, "scanning_keys", 0, 0)
        wcdb.scan_keys(db_storage, keys_file)
        _notify(progress, "decrypting", 0, 0)
        if not (decrypted / "contact").exists():
            wcdb.decrypt_all(db_storage, decrypted, keys_file)

        _notify(progress, "reading_contacts", 0, 0)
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
        msg_dbs = [
            p for p in sorted(decrypted.glob("message/message_*.db")) if reader40.message_tables(p)
        ]
        total_dbs = len(msg_dbs)
        _notify(progress, "reading_messages", 0, total_dbs)
        for idx, msg_db in enumerate(msg_dbs, 1):
            _notify(progress, "reading_messages", idx - 1, total_dbs)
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
            for talker_idx, (talker, rows) in enumerate(grouped.items(), 1):
                if talker_idx % 50 == 1:
                    _notify(progress, "reading_messages", idx - 1, total_dbs)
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
            _notify(progress, "reading_messages", idx, total_dbs)

        _notify(progress, "done", total_dbs, total_dbs)
        return ImportSummary(contacts=created, messages=inserted, skipped=skipped, last_rowid=0)
    except ImportCancelled:
        raise
    except Exception:
        failed = True
        raise
    finally:
        # 成功与异常路径都必须销毁临时目录（含 keys.json 与解密副本），
        # 避免明文密钥/聊天库残留在 work 目录。
        had_keys = keys_file.exists()
        try:
            # 不再 ignore_errors：删除失败必须可观测，否则会误报「已清理」
            shutil.rmtree(root)
        except FileNotFoundError:
            # 临时目录尚未产生（例如扫描密钥一开始就失败），无需清理
            pass
        except OSError as exc:
            # 只记录路径与异常信息，绝不记录密钥内容本身
            logger.warning("临时目录清理失败：%s（%s）", root, exc)
        else:
            if failed and had_keys:
                # 失败路径仍需 WARNING 级别：确认密钥已随目录一并销毁
                logger.warning("微信 4.0 导入失败，已清理临时密钥文件及解密目录：%s", root)
            else:
                logger.debug("已清理微信 4.0 导入临时目录：%s", root)
        # 顺带清扫上一轮被强杀留下的孤儿目录（进程外终止不会执行 finally）
        _sweep_stale_workdirs()


def _sweep_stale_workdirs(max_age_s: int = 1800) -> None:
    """删除 work/v4 下超过 max_age_s 的孤儿目录，兜住「进程被强杀」的残留。

    只处理 work/v4 的直接子目录；任何异常都吞掉，绝不影响导入主流程。
    """
    cutoff = time.time() - max_age_s
    try:
        base = default_workdir() / "v4"
        for child in base.iterdir():
            if child.is_dir() and child.stat().st_mtime < cutoff:
                shutil.rmtree(child, ignore_errors=True)
    except OSError:
        logger.debug("清扫 work/v4 残留失败，忽略", exc_info=True)


# 进程正常退出时也兜底扫一次（正常路径已在 finally 里调用）
atexit.register(_sweep_stale_workdirs)


def default_workdir() -> Path:
    path = config.data_dir() / "work"
    path.mkdir(parents=True, exist_ok=True)
    return path