from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.contacts import get_conn
from app.repo import contacts as rc
from app.repo import timeline as rt

router = APIRouter(prefix="/api/notes", tags=["notes"])


class NoteBody(BaseModel):
    contact_id: int | None = None
    contact_name: str | None = None
    text: str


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
    return {"event_id": rt.add_note(conn, contact_id, body.text)}