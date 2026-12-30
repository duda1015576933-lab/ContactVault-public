from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.contacts import get_conn
from app.extract import factory, fields as fmeta, pipeline
from app.extract.provider import ExtractionError
from app.repo import contacts as rc
from app.repo import timeline as rt

router = APIRouter(prefix="/api/notes", tags=["notes"])


class NoteBody(BaseModel):
    contact_id: int | None = None
    contact_name: str | None = None
    text: str


class NoteExtractBody(BaseModel):
    provider: str | None = None
    mode: str = "facts_only"


@router.post("")
def create_note(body: NoteBody, conn: sqlite3.Connection = Depends(get_conn)):
    if not body.text.strip():
        raise HTTPException(status_code=400, detail="记录内容不能为空")
    contact_id = body.contact_id
    if contact_id is not None and rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=400, detail=f"联系人不存在：{contact_id}")
    if contact_id is None:
        name = (body.contact_name or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="请提供联系人")
        found = rc.find_contact(conn, name)
        contact_id = found if found is not None else rc.create_contact(conn, name)
    event_id = rt.add_note(conn, contact_id, body.text)
    return {"event_id": event_id, "contact_id": contact_id}


@router.post("/{event_id}/extract")
def extract_note(
    event_id: int,
    body: NoteExtractBody | None = None,
    conn: sqlite3.Connection = Depends(get_conn),
):
    body = body or NoteExtractBody()
    if body.mode not in fmeta.EXTRACT_MODES:
        raise HTTPException(status_code=400, detail="mode 只支持 facts_only 或 full")
    row = conn.execute(
        "select id, contact_id, ts, detail from timeline_events where id = ?",
        (event_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"记录不存在：{event_id}")
    text = (row["detail"] or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="这条记录没有可提炼的正文")
    try:
        provider = factory.build_choice(conn, body.provider)
        counts = pipeline.extract_note(
            conn,
            int(row["contact_id"]),
            int(row["id"]),
            text,
            row["ts"],
            provider,
            mode=body.mode,
        )
    except ExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"contact_id": int(row["contact_id"]), "event_id": int(row["id"]), **counts}