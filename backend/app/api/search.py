from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from app.api.contacts import get_conn
from app.repo import search as rsearch

router = APIRouter(prefix="/api/search", tags=["search"])


@router.get("")
def search(
    q: str = "",
    contact_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
    from_ts: str | None = None,
    to_ts: str | None = None,
    sort: str = "recent",
    conn: sqlite3.Connection = Depends(get_conn),
):
    if not q.strip():
        raise HTTPException(status_code=400, detail="请输入搜索关键词")
    items = rsearch.search_messages(
        conn,
        q,
        contact_id=contact_id,
        limit=limit,
        offset=offset,
        from_ts=from_ts,
        to_ts=to_ts,
        sort=sort,
    )
    total = rsearch.count_messages(conn, q, contact_id=contact_id, from_ts=from_ts, to_ts=to_ts)
    contact_count = rsearch.count_contacts(
        conn, q, contact_id=contact_id, from_ts=from_ts, to_ts=to_ts
    )
    return {
        "items": items,
        "total": total,
        "contact_count": contact_count,
        "has_more": offset + len(items) < total,
    }


@router.get("/facts")
def search_facts(
    q: str = "",
    field: str | None = None,
    limit: int = 20,
    offset: int = 0,
    conn: sqlite3.Connection = Depends(get_conn),
):
    if not q.strip() and not field:
        raise HTTPException(status_code=400, detail="请输入关键词，或选择一个字段")
    items = rsearch.search_facts(conn, q, field=field, limit=limit, offset=offset)
    total = rsearch.count_facts(conn, q, field=field)
    return {"items": items, "total": total, "has_more": offset + len(items) < total}