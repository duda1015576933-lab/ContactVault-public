from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.contacts import get_conn
from app.repo import followups as rfu
from app.wechat import importer, keys, locator

router = APIRouter(prefix="/api/wechat", tags=["wechat"])


class ImportBody(BaseModel):
    account_dir: str
    key_hex: str | None = None
    repair_sender: bool = False


@router.get("/scan")
def scan(root: str = ""):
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


@router.post("/cleanup-me-facts")
def cleanup_me_facts(conn: sqlite3.Connection = Depends(get_conn)):
    """删除引用「我」说的话的事实；用于修复历史方向错误后的数据清理。"""
    cur = conn.execute(
        "delete from facts where source_id in"
        " (select id from messages where sender in ('me', 'self', '我'))"
    )
    conn.commit()
    return {"deleted": cur.rowcount}