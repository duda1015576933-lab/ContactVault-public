from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import asdict
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from app import db, relations
from app.models import Contact
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import messages as rm

router = APIRouter(prefix="/api/contacts", tags=["contacts"])


def get_conn() -> Iterator[sqlite3.Connection]:
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


class StarBulk(BaseModel):
    ids: list[int]
    starred: bool = True


class SnoozeBody(BaseModel):
    days: int = 7


class RelationBulk(BaseModel):
    ids: list[int]
    relation: str


@router.post("/relation-bulk")
def relation_bulk(body: RelationBulk, conn: sqlite3.Connection = Depends(get_conn)):
    if body.relation not in relations.RELATIONS:
        raise HTTPException(status_code=400, detail="关系类型不合法")
    for contact_id in body.ids:
        if rc.get_contact(conn, contact_id) is None:
            raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
        rc.set_relation(conn, contact_id, body.relation)
    return {"ok": True, "count": len(body.ids)}


@router.post("/star-bulk")
def star_bulk(body: StarBulk, conn: sqlite3.Connection = Depends(get_conn)):
    for contact_id in body.ids:
        rc.set_flags(conn, contact_id, is_starred=1 if body.starred else 0)
    return {"ok": True, "count": len(body.ids)}


class ContactPatch(BaseModel):
    primary_name: str | None = None
    aliases: list[str] | None = None
    tags: list[str] | None = None
    follow_cycle_days: int | None = None
    is_starred: int | None = None
    tier: str | None = None
    archived: int | None = None
    relation: str | None = None
    relation_source: str | None = None


@router.get("")
def list_contacts(
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
    view: str = "people",
    include_demo: int = 0,
    sort: str = "recent",
    tag: str | None = None,
    relation: str | None = None,
    conn: sqlite3.Connection = Depends(get_conn),
):
    demo = bool(include_demo)
    items = rc.list_contacts(
        conn,
        q=q,
        limit=limit,
        offset=offset,
        view=view,
        include_demo=demo,
        sort=sort,
        tag=tag,
        relation=relation,
    )
    total = rc.count_contacts(
        conn, q=q, view=view, include_demo=demo, tag=tag, relation=relation
    )
    return {"items": [asdict(c) for c in items], "total": total}


@router.get("/counts")
def counts(include_demo: int = 0, conn: sqlite3.Connection = Depends(get_conn)):
    return rc.view_counts(conn, bool(include_demo))


@router.post("/{contact_id}/snooze")
def snooze(contact_id: int, body: SnoozeBody, conn: sqlite3.Connection = Depends(get_conn)):
    if rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    until = rc.snooze(conn, contact_id, body.days)
    return {"snoozed_until": until}


@router.get("/lookup")
def lookup_contact(name: str, conn: sqlite3.Connection = Depends(get_conn)):
    found = rc.find_contact(conn, name)
    return {"exists": found is not None, "contact_id": found}


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


@router.get("/{contact_id}/export.md")
def export_contact_markdown(contact_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
    """把单个联系人导出成 Markdown（本机生成，不联网）。

    用于换机/备份/分享给本人核对；只导出当前有效事实与最近 200 条消息。
    """
    contact = rc.get_contact(conn, contact_id)
    if contact is None:
        raise HTTPException(status_code=404, detail="联系人不存在")

    profile = rf.grouped_current(conn, contact_id)
    messages = rm.list_messages(conn, contact_id, limit=200, offset=0)

    lines: list[str] = [f"# {contact.primary_name}", ""]
    meta = [
        ("关系", contact.relation),
        ("标签", "、".join(contact.tags) or "—"),
        ("别名", "、".join(contact.aliases) or "—"),
        ("跟进周期", f"{contact.follow_cycle_days} 天" if contact.follow_cycle_days else "—"),
        ("上次联系", contact.last_contact_at or "—"),
        ("下次到期", contact.next_due_at or "—"),
        ("消息数", str(contact.message_count)),
    ]
    lines.extend(f"- {key}：{value}" for key, value in meta)
    lines.append("")

    lines.append("## 画像要点")
    if profile["total"]:
        for module in profile["modules"]:
            lines.append(f"### {module['module']}")
            for entry in module["fields"]:
                src = f"（原话：{entry['quote']}）" if entry.get("quote") else ""
                lines.append(
                    f"- **{entry['field']}**：{_md_escape(str(entry.get('value', '')))}"
                    f" · {entry.get('observed_at', '')}{src}"
                )
            lines.append("")
    else:
        lines.extend(["还没有已确认的画像要点。", ""])

    lines.append("## 最近消息（最新在前，最多 200 条）")
    if messages:
        for message in messages:
            who = "我" if message.sender in {"me", "self", "我"} else contact.primary_name
            lines.append(f"- {message.ts} · {who}：{_md_escape(message.text)}")
    else:
        lines.append("- 暂无消息")
    lines.append("")

    filename = quote(f"{contact.primary_name}.md".replace("/", "_").replace("\\\\", "_"))
    body = "\n".join(lines)
    return Response(
        content=body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )

@router.get("/{contact_id}")
def get_contact(contact_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    contact = rc.get_contact(conn, contact_id)
    if contact is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    return asdict(contact)


@router.get("/{contact_id}/messages")
def get_messages(
    contact_id: int,
    limit: int = 100,
    offset: int = 0,
    around_id: int | None = None,
    conn: sqlite3.Connection = Depends(get_conn),
):
    if rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    if around_id is not None:
        items = rm.messages_around(conn, contact_id, around_id, limit=max(limit, 20))
        return {"items": [asdict(m) for m in items], "next_offset": None}
    items = rm.list_messages(conn, contact_id, limit=limit, offset=offset)
    next_offset = offset + len(items) if len(items) == limit else None
    return {"items": [asdict(m) for m in items], "next_offset": next_offset}


@router.patch("/{contact_id}")
def patch_contact(
    contact_id: int, body: ContactPatch, conn: sqlite3.Connection = Depends(get_conn)
):
    contact = rc.get_contact(conn, contact_id)
    if contact is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    if body.primary_name is not None:
        name = body.primary_name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="姓名不能为空")
        if len(name) > 60:
            raise HTTPException(status_code=400, detail="姓名过长（最多 60 字）")
        other = conn.execute(
            "select id from contacts where primary_name = ? and id != ?",
            (name, contact_id),
        ).fetchone()
        if other is not None:
            raise HTTPException(status_code=409, detail=f"已存在同名联系人：{name}")
        conn.execute(
            "update contacts set primary_name = ?, updated_at = ? where id = ?",
            (name, datetime.now().isoformat(timespec="seconds"), contact_id),
        )
        conn.commit()
    if body.aliases is not None:
        for alias in body.aliases:
            rc.add_alias(conn, contact_id, alias)
    if body.tags is not None or body.follow_cycle_days is not None:
        import json

        tags = body.tags if body.tags is not None else contact.tags
        cycle = (
            body.follow_cycle_days
            if body.follow_cycle_days is not None
            else contact.follow_cycle_days
        )
        conn.execute(
            "update contacts set tags_json = ?, follow_cycle_days = ? where id = ?",
            (json.dumps(tags, ensure_ascii=False), cycle, contact_id),
        )
        conn.commit()
        if body.follow_cycle_days is not None:
            from app.repo import followups as rfu

            rfu.set_cycle(conn, contact_id, body.follow_cycle_days)
    if body.archived is not None:
        rc.set_archived(conn, contact_id, bool(body.archived))
    if body.is_starred is not None or body.tier is not None:
        rc.set_flags(
            conn,
            contact_id,
            is_starred=body.is_starred,
            tier=body.tier,
        )
    if body.relation is not None:
        if body.relation not in relations.RELATIONS:
            raise HTTPException(status_code=400, detail="关系类型不合法")
        source = body.relation_source or "manual"
        if source not in ("manual", "tag"):
            source = "manual"
        rc.set_relation(conn, contact_id, body.relation, source)
    updated = rc.get_contact(conn, contact_id)
    assert updated is not None
    return asdict(updated)


@router.delete("/{contact_id}")
def delete_contact(
    contact_id: int, purge: bool = True, conn: sqlite3.Connection = Depends(get_conn)
):
    if not rc.delete_contact(conn, contact_id, purge_messages=purge):
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    return {"deleted": True, "purged_messages": purge}