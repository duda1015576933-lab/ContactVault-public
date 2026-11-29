from __future__ import annotations

import os
import sys

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
import sqlite3

from app import config
from app.api.contacts import get_conn

router = APIRouter(prefix="/api/data", tags=["data"])


@router.get("/path")
def data_path():
    path = str(config.db_path())
    username = os.environ.get("USERNAME") or os.environ.get("USER")
    display = path
    if username:
        display = path.replace(f"\\{username}\\", "\\…\\").replace(
            f"/{username}/", "/…/"
        )
    return {"path": path, "display": display, "dir": str(config.data_dir())}


@router.post("/open-folder")
def open_folder():
    directory = config.data_dir()
    if not directory.exists():
        raise HTTPException(status_code=400, detail="数据目录还不存在，导入一次数据后再生效")
    try:
        if sys.platform == "win32":
            os.startfile(str(directory))  # noqa: S606
        elif sys.platform == "darwin":
            os.system(f'open "{directory}"')  # noqa: S605
        else:
            os.system(f'xdg-open "{directory}"')  # noqa: S605
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"打不开目录：{exc}") from exc
    return {"ok": True, "path": str(directory)}


@router.get("/stats")
def stats(conn: sqlite3.Connection = Depends(get_conn)):
    def one(sql: str) -> int:
        return int(conn.execute(sql).fetchone()[0])

    size = 0
    try:
        size = config.db_path().stat().st_size
    except OSError:
        size = 0
    return {
        "contacts": one("select count(*) from contacts where archived = 0 and is_demo = 0"),
        "all_contacts": one(
            "select count(*) from contacts where archived = 0 and is_demo = 0 and tier != 'service'"
        ),
        "service": one(
            "select count(*) from contacts where archived = 0 and is_demo = 0 and tier = 'service'"
        ),
        "archived": one("select count(*) from contacts where archived = 1"),
        "messages": one("select count(*) from messages"),
        "facts": one("select count(*) from facts where status = 'active'"),
        "db_bytes": size,
    }


class ResetBody(BaseModel):
    confirm: str = ""


@router.post("/reset")
def reset_archive(body: ResetBody, conn: sqlite3.Connection = Depends(get_conn)):
    """清空档案（保留模型/偏好设置），用于重新开始。"""
    if body.confirm != "清空全部数据":
        raise HTTPException(status_code=400, detail="请输入「清空全部数据」以确认")
    tables = [
        "followups",
        "timeline_events",
        "facts",
        "messages",
        "extract_tasks",
        "sources",
        "import_runs",
        "contacts",
    ]
    for table in tables:
        conn.execute(f"delete from {table}")
    try:
        conn.execute("delete from sqlite_sequence")
    except sqlite3.OperationalError:
        # 没有 AUTOINCREMENT 表时 sqlite_sequence 不存在，忽略即可
        pass
    conn.commit()
    conn.execute("vacuum")
    return {"ok": True, "cleared": tables}
