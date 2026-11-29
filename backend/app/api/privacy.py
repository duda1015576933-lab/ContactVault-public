from __future__ import annotations

import io
import logging
import sqlite3
import uuid
import zipfile
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app import config, db
from app.api import lock as lock_api
from app.api.contacts import get_conn
from app.repo import settings as rs

router = APIRouter(prefix="/api", tags=["privacy"])

logger = logging.getLogger(__name__)

DISCLAIMER_KEY = "disclaimer_acked"
PREF_DEFAULTS = {"default_cycle_days": 30, "quiet_days": 90, "snooze_days": 7}


class PreferencesBody(BaseModel):
    default_cycle_days: int | None = None
    quiet_days: int | None = None
    snooze_days: int | None = None


@router.get("/settings/preferences")
def get_preferences(conn: sqlite3.Connection = Depends(get_conn)):
    out = {}
    for key, default in PREF_DEFAULTS.items():
        raw = rs.get_setting(conn, key)
        try:
            out[key] = int(raw) if raw is not None else default
        except (TypeError, ValueError):
            out[key] = default
    return out


@router.put("/settings/preferences")
def put_preferences(
    body: PreferencesBody, conn: sqlite3.Connection = Depends(get_conn)
):
    limits = {
        "default_cycle_days": (1, 365, "默认跟进周期"),
        "quiet_days": (7, 730, "很久没聊阈值"),
        "snooze_days": (1, 365, "稍后提醒天数"),
    }
    values = body.model_dump(exclude_none=True)
    for key, value in values.items():
        low, high, label = limits[key]
        if not (low <= int(value) <= high):
            raise HTTPException(
                status_code=400, detail=f"{label}需在 {low}–{high} 之间"
            )
    for key, value in values.items():
        rs.set_setting(conn, key, str(int(value)))
    return get_preferences(conn)


@router.get("/meta")
def meta(conn: sqlite3.Connection = Depends(get_conn)):
    return {"disclaimer_acked": rs.get_setting(conn, DISCLAIMER_KEY) == "1"}


@router.post("/disclaimer/ack")
def ack_disclaimer(conn: sqlite3.Connection = Depends(get_conn)):
    rs.set_setting(conn, DISCLAIMER_KEY, "1")
    return {"ok": True}


@router.get("/export")
def export_archive():
    db_file = config.db_path()
    if not db_file.exists():
        raise HTTPException(status_code=400, detail="还没有任何数据可以导出")
    snapshot = config.data_dir() / f".export-{uuid.uuid4().hex}.db"
    source = db.connect()
    target = sqlite3.connect(snapshot)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    try:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, arcname="contactvault.db")
            archive.writestr(
                "README.txt",
                "人脉档案数据导出\n"
                f"导出时间：{datetime.now().isoformat(timespec='seconds')}\n"
                "contactvault.db 可用 sqlite3 打开；其中含聊天原文与联系信息，请妥善保管。\n",
            )
    finally:
        try:
            snapshot.unlink()
        except OSError:
            pass
    buffer.seek(0)
    filename = f"contactvault-{datetime.now():%Y%m%d-%H%M}.zip"
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


RESTORE_MAX_BYTES = 300 * 1024 * 1024
REQUIRED_TABLES = {"contacts", "messages", "facts"}


def _count_active_tasks(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "select count(*) from extract_tasks where status in ('queued','running')"
    ).fetchone()
    return int(row[0]) if row else 0


def _prune_backups(folder, keep: int = 5) -> None:
    files = sorted(folder.glob("restore-*.db"), key=lambda p: p.stat().st_mtime)
    for old in files[:-keep]:
        try:
            old.unlink()
        except OSError:
            pass


@router.post("/restore")
async def restore_archive(
    request: Request, conn: sqlite3.Connection = Depends(get_conn)
):
    """用导出的 zip 覆盖当前数据库；覆盖前自动备份当前库。"""
    if _count_active_tasks(conn) > 0:
        raise HTTPException(status_code=409, detail="抽取任务进行中，请先暂停或等它结束")

    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="备份文件是空的")
    if len(data) > RESTORE_MAX_BYTES:
        raise HTTPException(status_code=400, detail="备份文件超过 300 MB")

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = next(
                (
                    item
                    for item in archive.infolist()
                    if not item.is_dir() and item.filename.endswith("contactvault.db")
                ),
                None,
            )
            if info is None:
                raise HTTPException(status_code=400, detail="zip 里没有 contactvault.db")
            if info.file_size > RESTORE_MAX_BYTES:
                raise HTTPException(status_code=400, detail="数据库超过 300 MB")
            payload = archive.read(info)
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="不是有效的备份 zip") from None

    if not payload.startswith(b"SQLite format 3\x00"):
        raise HTTPException(status_code=400, detail="contactvault.db 不是 SQLite 文件")

    tmp = config.data_dir() / f".restore-{uuid.uuid4().hex}.db"
    tmp.write_bytes(payload)
    try:
        try:
            source = sqlite3.connect(tmp)
            try:
                check = source.execute("pragma integrity_check").fetchone()
                if not check or check[0] != "ok":
                    raise HTTPException(
                        status_code=400, detail="备份数据库完整性校验失败"
                    )
                tables = {
                    row[0]
                    for row in source.execute(
                        "select name from sqlite_master where type='table'"
                    )
                }
            finally:
                source.close()
        except sqlite3.DatabaseError as exc:
            # 头 16 字节合法、页结构损坏（截断/半包/非 SQLite 页）时 sqlite 抛
            # DatabaseError 而不是返回非 ok；原实现让异常穿透成 500。
            logger.warning("restore: 备份库不可用 (%s)", exc)
            raise HTTPException(
                status_code=400, detail="备份数据库完整性校验失败"
            ) from exc

        missing = REQUIRED_TABLES - tables
        if missing:
            raise HTTPException(
                status_code=400, detail=f"备份缺少数据表：{'、'.join(sorted(missing))}"
            )

        backups = config.data_dir() / "backups"
        backups.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = backups / f"restore-{stamp}.db"

        conn.commit()
        saved = sqlite3.connect(backup_path)
        try:
            conn.backup(saved)
        finally:
            saved.close()

        conn.execute("pragma wal_checkpoint(truncate)")
        source = sqlite3.connect(tmp)
        try:
            source.backup(conn)
        finally:
            source.close()
        conn.commit()
        _prune_backups(backups)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass

    lock_api.reset()
    return {"ok": True, "backup": backup_path.name}