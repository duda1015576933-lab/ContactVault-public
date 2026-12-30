from __future__ import annotations

import threading
import uuid
from pathlib import Path

from app import db
from app.repo import followups as rfu
from app.wechat import importer, keys, locator

STAGE_LABELS = {
    "queued": "准备开始导入…",
    "scanning_keys": "正在读取本机微信进程密钥…",
    "decrypting": "正在解密消息库副本…",
    "reading_contacts": "正在读取联系人列表…",
    "reading_messages": "正在导入聊天记录…",
    "refreshing": "正在更新最近联系时间…",
    "done": "导入完成",
    "cancelled": "已取消导入，临时解密副本已清理",
    "error": "导入失败",
}

_LOCK = threading.Condition()
_TASKS: dict[str, dict] = {}
_CANCELLED: set[str] = set()
_ACTIVE_ID: str | None = None


def _run_worker(
    task_id: str,
    account: locator.WeChatAccount,
    provider,
    repair_sender: bool,
) -> None:
    global _ACTIVE_ID

    def on_progress(stage: str, done: int, total: int) -> bool:
        with _LOCK:
            if task_id in _CANCELLED:
                return False
            task = _TASKS.get(task_id)
            if task is not None:
                task["stage"] = stage
                task["done"] = done
                task["total"] = total
                if stage == "reading_messages" and total > 0:
                    task["stage_label"] = f"正在导入聊天记录（{done}/{total} 个分库）…"
                else:
                    task["stage_label"] = STAGE_LABELS.get(stage, stage)
            return True

    try:
        with db.connect() as conn:
            summary = importer.import_account(
                conn,
                account,
                provider,
                importer.default_workdir(),
                repair_sender=repair_sender,
                progress=on_progress,
            )
            if not on_progress("refreshing", 0, 0):
                raise importer.ImportCancelled("已取消微信导入")
            rfu.refresh_last_contact(conn)
        with _LOCK:
            task = _TASKS[task_id]
            task["status"] = "done"
            task["stage"] = "done"
            task["stage_label"] = STAGE_LABELS["done"]
            task["contacts"] = summary.contacts
            task["messages"] = summary.messages
            task["skipped"] = summary.skipped
            task["last_rowid"] = summary.last_rowid
    except importer.ImportCancelled:
        with _LOCK:
            task = _TASKS[task_id]
            task["status"] = "cancelled"
            task["stage"] = "cancelled"
            task["stage_label"] = STAGE_LABELS["cancelled"]
    except Exception as exc:
        with _LOCK:
            task = _TASKS[task_id]
            task["status"] = "error"
            task["stage"] = "error"
            task["stage_label"] = STAGE_LABELS["error"]
            task["error"] = str(exc)
    finally:
        with _LOCK:
            if _ACTIVE_ID == task_id:
                _ACTIVE_ID = None
            _LOCK.notify_all()


def start_import(
    account_dir: str,
    key_hex: str | None = None,
    repair_sender: bool = False,
) -> dict:
    global _ACTIVE_ID
    accounts = locator.locate_accounts(Path(account_dir))
    account = accounts[0]
    provider = (
        keys.ManualKeyProvider(key_hex) if key_hex else keys.ProcessKeyProvider()
    )
    with _LOCK:
        if _ACTIVE_ID is not None:
            active = _TASKS.get(_ACTIVE_ID)
            if active is not None and active["status"] == "running":
                return {**active, "duplicate": True}
        task_id = uuid.uuid4().hex[:12]
        record = {
            "id": task_id,
            "status": "running",
            "stage": "queued",
            "stage_label": STAGE_LABELS["queued"],
            "done": 0,
            "total": 0,
            "account_dir": str(account.account_dir),
            "version": account.version,
            "repair_sender": repair_sender,
            "contacts": 0,
            "messages": 0,
            "skipped": 0,
            "last_rowid": 0,
            "repaired": repair_sender,
            "error": "",
            "duplicate": False,
        }
        _TASKS[task_id] = record
        _ACTIVE_ID = task_id
        worker = threading.Thread(
            target=_run_worker,
            args=(task_id, account, provider, repair_sender),
            daemon=True,
        )
        worker.start()
        return dict(record)


def get_task(task_id: str) -> dict | None:
    with _LOCK:
        task = _TASKS.get(task_id)
        return dict(task) if task is not None else None


def cancel_task(task_id: str) -> bool:
    with _LOCK:
        task = _TASKS.get(task_id)
        if task is None or task["status"] != "running":
            return False
        _CANCELLED.add(task_id)
        return True


def wait_idle(timeout: float = 10.0) -> bool:
    with _LOCK:
        return _LOCK.wait_for(lambda: _ACTIVE_ID is None, timeout=timeout)


def reset() -> None:
    with _LOCK:
        if _ACTIVE_ID is not None:
            _CANCELLED.add(_ACTIVE_ID)
    wait_idle(5.0)
    with _LOCK:
        _TASKS.clear()
        _CANCELLED.clear()
