from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.contacts import get_conn
from app.repo import followups as rfu
from app.repo import settings as rset
from app.wechat import importer, keys, locator, tasks as wx_tasks

router = APIRouter(prefix="/api/wechat", tags=["wechat"])

# 直读默认关闭（合规评估 §3）：用户必须在导入页显式确认风险后才写入 1。
DIRECT_KEY = "wechat_direct_enabled"


class ImportBody(BaseModel):
    account_dir: str
    key_hex: str | None = None
    repair_sender: bool = False


class DirectBody(BaseModel):
    enabled: bool
    confirm: bool = False


def _direct_enabled(conn: sqlite3.Connection) -> bool:
    return rset.get_setting(conn, DIRECT_KEY) == "1"


def _require_direct(conn: sqlite3.Connection) -> None:
    if not _direct_enabled(conn):
        raise HTTPException(
            status_code=403,
            detail="微信直读默认关闭：请先在导入页开启并确认「本机微信库读取风险」",
        )


@router.get("/direct")
def get_direct(conn: sqlite3.Connection = Depends(get_conn)):
    return {"enabled": _direct_enabled(conn)}


@router.post("/direct")
def set_direct(body: DirectBody, conn: sqlite3.Connection = Depends(get_conn)):
    if body.enabled and not body.confirm:
        raise HTTPException(
            status_code=400, detail="开启微信直读需要明确确认风险（confirm=true）"
        )
    rset.set_setting(conn, DIRECT_KEY, "1" if body.enabled else "0")
    return {"enabled": body.enabled}


@router.get("/scan")
def scan(root: str = "", conn: sqlite3.Connection = Depends(get_conn)):
    _require_direct(conn)
    if root:
        try:
            accounts = locator.locate_accounts(Path(root))
        except locator.UnsupportedWeChatLayout as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return [
            {
                "version": account.version,
                "account_dir": str(account.account_dir),
                "display_root": root,
            }
            for account in accounts
        ]
    results = []
    for candidate in locator.default_roots():
        try:
            accounts = locator.locate_accounts(candidate)
        except locator.UnsupportedWeChatLayout:
            continue
        for account in accounts:
            results.append(
                {
                    "version": account.version,
                    "account_dir": str(account.account_dir),
                    "display_root": str(candidate),
                }
            )
    return results


@router.post("/import")
def import_wechat(body: ImportBody, conn: sqlite3.Connection = Depends(get_conn)):
    _require_direct(conn)
    try:
        accounts = locator.locate_accounts(Path(body.account_dir))
    except locator.UnsupportedWeChatLayout as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    account = accounts[0]
    provider = keys.ManualKeyProvider(body.key_hex) if body.key_hex else keys.ProcessKeyProvider()
    try:
        summary = importer.import_account(
            conn, account, provider, importer.default_workdir(), repair_sender=body.repair_sender
        )
    except (
        keys.WeChatKeyError,
        importer.decrypt.WeChatDecryptError,
        importer.reader.UnsupportedSchema,
        FileNotFoundError,
    ) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rfu.refresh_last_contact(conn)
    return {
        "contacts": summary.contacts,
        "messages": summary.messages,
        "skipped": summary.skipped,
        "last_rowid": summary.last_rowid,
        "repaired": body.repair_sender,
    }


@router.post("/tasks")
def start_wechat_task(body: ImportBody, conn: sqlite3.Connection = Depends(get_conn)):
    _require_direct(conn)
    try:
        return wx_tasks.start_import(
            body.account_dir, body.key_hex, repair_sender=body.repair_sender
        )
    except (locator.UnsupportedWeChatLayout, keys.WeChatKeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/tasks/{task_id}")
def get_wechat_task(task_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    _require_direct(conn)
    task = wx_tasks.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@router.post("/tasks/{task_id}/cancel")
def cancel_wechat_task(task_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    _require_direct(conn)
    if not wx_tasks.cancel_task(task_id):
        raise HTTPException(status_code=404, detail="任务不存在或已结束")
    return {"ok": True}


@router.post("/cleanup-me-facts")
def cleanup_me_facts(conn: sqlite3.Connection = Depends(get_conn)):
    """删除引用「我」说的话的事实；用于修复历史方向错误后的数据清理。"""
    cur = conn.execute(
        "delete from facts where source_id in"
        " (select id from messages where sender in ('me', 'self', '我'))"
    )
    conn.commit()
    return {"deleted": cur.rowcount}