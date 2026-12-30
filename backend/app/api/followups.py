from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.contacts import get_conn
from app.repo import contacts as rc
from app.repo import followups as rfu
from app.repo import settings as rsettings
from app.repo import timeline

router = APIRouter(prefix="/api", tags=["followups"])


class TouchBody(BaseModel):
    channel: str | None = None
    note: str | None = None


class UndoTouchBody(BaseModel):
    previous: dict
    followup_id: int | None = None
    event_id: int | None = None


class CycleBulkBody(BaseModel):
    ids: list[int]
    days: int | None = None


def _quiet_days(conn: sqlite3.Connection) -> int:
    raw = rsettings.get_setting(conn, "quiet_days")
    try:
        days = int(raw) if raw else 90
    except (TypeError, ValueError):
        days = 90
    return days if 7 <= days <= 730 else 90


@router.post("/contacts/{contact_id}/touch")
def touch_contact(
    contact_id: int, body: TouchBody, conn: sqlite3.Connection = Depends(get_conn)
):
    result = rfu.touch(conn, contact_id, channel=body.channel, note=body.note)
    if result is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    return result


@router.post("/contacts/{contact_id}/touch/undo")
def undo_touch(
    contact_id: int, body: UndoTouchBody, conn: sqlite3.Connection = Depends(get_conn)
):
    ok = rfu.undo_touch(
        conn,
        contact_id,
        body.previous,
        followup_id=body.followup_id,
        event_id=body.event_id,
    )
    if not ok:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    return {"ok": True}


@router.get("/today")
def today(important_only: bool = False, conn: sqlite3.Connection = Depends(get_conn)):
    buckets = rfu.due_buckets(conn)
    days = _quiet_days(conn)
    try:
        snooze_days = int(rsettings.get_setting(conn, "snooze_days") or 7)
    except (TypeError, ValueError):
        snooze_days = 7
    return {
        **buckets,
        "birthdays": rfu.birthdays_soon(conn),
        "quiet": rfu.quiet_contacts(conn, days=days, important_only=important_only),
        "quiet_total": rfu.quiet_total(conn, days=days, important_only=important_only),
        "quiet_days": days,
        "quiet_limit": 12,
        "default_cycle_days": rfu.default_cycle(conn),
        "snooze_days": snooze_days,
        "relation_cycle_candidates": rfu.count_relation_cycle_candidates(conn),
    }


@router.post("/contacts/cycle-by-relation")
def apply_cycle_by_relation(conn: sqlite3.Connection = Depends(get_conn)):
    """按关系为尚未设置周期的联系人套用默认周期。"""
    return {"updated": rfu.apply_relation_default_cycles(conn)}


@router.put("/contacts/{contact_id}/cycle")
def set_cycle(
    contact_id: int, days: int | None = None, conn: sqlite3.Connection = Depends(get_conn)
):
    if rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    if days is not None and not (1 <= days <= 365):
        raise HTTPException(status_code=400, detail="跟进周期需在 1–365 天之间")
    rfu.set_cycle(conn, contact_id, days)
    return {"ok": True, "follow_cycle_days": days}


@router.put("/contacts/cycle-bulk")
def set_cycle_bulk(
    body: CycleBulkBody, conn: sqlite3.Connection = Depends(get_conn)
):
    """批量设置/清空跟进周期。days 为空表示清空。"""
    if body.days is not None and not (1 <= body.days <= 365):
        raise HTTPException(status_code=400, detail="跟进周期需在 1–365 天之间")
    changed = 0
    for contact_id in body.ids:
        if rc.get_contact(conn, contact_id) is None:
            continue
        rfu.set_cycle(conn, contact_id, body.days)
        changed += 1
    return {"updated": changed}


@router.get("/contacts/{contact_id}/events")
def list_events(contact_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    if rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    return {"items": timeline.list_events(conn, contact_id)}