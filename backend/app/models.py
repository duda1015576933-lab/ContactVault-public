from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Contact:
    id: int
    primary_name: str
    aliases: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    follow_cycle_days: int | None = None
    last_contact_at: str | None = None
    next_due_at: str | None = None
    wechat_id: str | None = None
    is_starred: int = 0
    tier: str = "unknown"
    relation: str = "other"
    relation_source: str = "default"
    is_demo: int = 0
    archived: int = 0
    message_count: int = 0
    fact_count: int = 0
    last_text: str | None = None


def contact_from_row(row: sqlite3.Row) -> Contact:
    return Contact(
        id=row["id"],
        primary_name=row["primary_name"],
        aliases=json.loads(row["aliases_json"] or "[]"),
        tags=json.loads(row["tags_json"] or "[]"),
        follow_cycle_days=row["follow_cycle_days"],
        last_contact_at=row["last_contact_at"],
        next_due_at=row["next_due_at"],
        wechat_id=row["wechat_id"],
        is_starred=row["is_starred"] if "is_starred" in row.keys() else 0,
        tier=row["tier"] if "tier" in row.keys() else "unknown",
        relation=row["relation"] if "relation" in row.keys() else "other",
        relation_source=(
            row["relation_source"] if "relation_source" in row.keys() else "default"
        ),
        is_demo=row["is_demo"] if "is_demo" in row.keys() else 0,
        archived=row["archived"] if "archived" in row.keys() else 0,
        message_count=row["message_count"] if "message_count" in row.keys() else 0,
        fact_count=row["fact_count"] if "fact_count" in row.keys() else 0,
        last_text=row["last_text"] if "last_text" in row.keys() else None,
    )


@dataclass(frozen=True)
class Message:
    id: int
    contact_id: int
    source_id: int
    ts: str
    sender: str
    text: str


def message_from_row(row: sqlite3.Row) -> Message:
    return Message(
        id=row["id"],
        contact_id=row["contact_id"],
        source_id=row["source_id"],
        ts=row["ts"],
        sender=row["sender"],
        text=row["text"],
    )