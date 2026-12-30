from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timedelta

DEFAULT_CYCLE = 30
STALE_AFTER = 60


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def default_cycle(conn: sqlite3.Connection) -> int:
    """全局默认跟进周期；用户可在设置里改，缺省 30 天。"""
    row = conn.execute(
        "select value_json from settings where key = 'default_cycle_days'"
    ).fetchone()
    if row:
        try:
            days = int(row["value_json"])
            if 1 <= days <= 365:
                return days
        except (TypeError, ValueError):
            pass
    return DEFAULT_CYCLE


def set_cycle(conn: sqlite3.Connection, contact_id: int, days: int | None) -> None:
    row = conn.execute(
        "select last_contact_at from contacts where id = ?", (contact_id,)
    ).fetchone()
    if row is None:
        return
    last = row["last_contact_at"]
    next_due = None
    if days and last:
        next_due = (
            datetime.fromisoformat(last) + timedelta(days=max(1, days))
        ).isoformat(timespec="seconds")
    conn.execute(
        "update contacts set follow_cycle_days = ?, next_due_at = ?, updated_at = ? where id = ?",
        (days, next_due, _now().isoformat(timespec="seconds"), contact_id),
    )
    conn.commit()


def touch(
    conn: sqlite3.Connection,
    contact_id: int,
    channel: str | None = None,
    note: str | None = None,
) -> dict | None:
    row = conn.execute(
        "select follow_cycle_days, last_contact_at, next_due_at, last_contact_source"
        " from contacts where id = ?",
        (contact_id,),
    ).fetchone()
    if row is None:
        return None
    cycle = row["follow_cycle_days"] or default_cycle(conn)
    now = _now()
    next_due = (now + timedelta(days=cycle)).isoformat(timespec="seconds")
    conn.execute(
        "update contacts set last_contact_at = ?, next_due_at = ?, updated_at = ?,"
        " last_contact_source = 'manual',"
        " follow_cycle_days = coalesce(follow_cycle_days, ?) where id = ?",
        (
            now.isoformat(timespec="seconds"),
            next_due,
            now.isoformat(timespec="seconds"),
            cycle,
            contact_id,
        ),
    )
    followup_id = int(
        conn.execute(
            "insert into followups(contact_id, planned_at, done_at, channel, note)"
            " values (?, ?, ?, ?, ?)",
            (contact_id, now.isoformat(timespec="seconds"), now.isoformat(timespec="seconds"), channel, note),
        ).lastrowid
    )
    event_id = int(
        conn.execute(
            "insert into timeline_events(contact_id, ts, kind, title, detail)"
            " values (?, ?, 'followup', ?, ?)",
            (contact_id, now.isoformat(timespec="seconds"), channel or "接触", note or ""),
        ).lastrowid
    )
    conn.commit()
    return {
        "last_contact_at": now.isoformat(timespec="seconds"),
        "next_due_at": next_due,
        "cycle_days": cycle,
        "followup_id": followup_id,
        "event_id": event_id,
        "previous": {
            "last_contact_at": row["last_contact_at"],
            "next_due_at": row["next_due_at"],
            "last_contact_source": row["last_contact_source"],
            "follow_cycle_days": row["follow_cycle_days"],
        },
    }


def undo_touch(
    conn: sqlite3.Connection,
    contact_id: int,
    previous: dict,
    followup_id: int | None = None,
    event_id: int | None = None,
) -> bool:
    """撤销一次「已联系」：还原上次接触时间并删除刚写的两条记录。"""
    row = conn.execute("select id from contacts where id = ?", (contact_id,)).fetchone()
    if row is None:
        return False
    conn.execute(
        "update contacts set last_contact_at = ?, next_due_at = ?, last_contact_source = ?,"
        " follow_cycle_days = ? where id = ?",
        (
            previous.get("last_contact_at"),
            previous.get("next_due_at"),
            previous.get("last_contact_source"),
            previous.get("follow_cycle_days"),
            contact_id,
        ),
    )
    if followup_id:
        conn.execute("delete from followups where id = ? and contact_id = ?", (followup_id, contact_id))
    if event_id:
        conn.execute("delete from timeline_events where id = ? and contact_id = ?", (event_id, contact_id))
    conn.commit()
    return True


def refresh_last_contact(conn: sqlite3.Connection, contact_id: int | None = None) -> int:
    """用聊天记录里最新的消息时间推进 last_contact_at。

    只往「更晚」推进，不会覆盖用户手动记的接触；有跟进周期的顺带重算到期日。
    """
    sql = (
        "select c.id, c.last_contact_at, c.follow_cycle_days, c.last_contact_source,"
        " (select max(m.ts) from messages m where m.contact_id = c.id) as last_msg"
        " from contacts c where 1 = 1"
    )
    params: tuple = ()
    if contact_id is not None:
        sql += " and c.id = ?"
        params = (contact_id,)
    changed = 0
    now = _now().isoformat(timespec="seconds")
    for row in conn.execute(sql, params):
        last_msg = row["last_msg"]
        if not last_msg:
            continue
        current = row["last_contact_at"]
        if row["last_contact_source"] == "manual":
            continue
        if current and current >= last_msg:
            continue
        cycle = row["follow_cycle_days"]
        next_due = None
        if cycle:
            next_due = (
                datetime.fromisoformat(last_msg) + timedelta(days=cycle)
            ).isoformat(timespec="seconds")
        conn.execute(
            "update contacts set last_contact_at = ?, next_due_at = ?, updated_at = ?,"
            " last_contact_source = 'chat' where id = ?",
            (last_msg, next_due, now, row["id"]),
        )
        changed += 1
    conn.commit()
    return changed


def due_buckets(conn: sqlite3.Connection, today: date | None = None) -> dict:
    today = today or date.today()
    soon_limit = today + timedelta(days=7)
    rows = conn.execute(
        "select id, primary_name, aliases_json, follow_cycle_days, last_contact_at, next_due_at"
        " from contacts where archived = 0 and last_contact_at is not null"
        " and next_due_at is not null order by next_due_at"
    ).fetchall()
    import json

    def item(row) -> dict:
        return {
            "id": row["id"],
            "primary_name": row["primary_name"],
            "aliases": json.loads(row["aliases_json"] or "[]"),
            "follow_cycle_days": row["follow_cycle_days"],
            "last_contact_at": row["last_contact_at"],
            "next_due_at": row["next_due_at"],
        }

    overdue, due_soon = [], []
    for row in rows:
        due = date.fromisoformat(row["next_due_at"][:10])
        if due < today:
            overdue.append(item(row))
        elif due <= soon_limit:
            due_soon.append(item(row))
    return {"overdue": overdue, "due_soon": due_soon}

_BIRTH_FULL = re.compile(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})")
_BIRTH_SHORT = re.compile(r"(?<!\d)(\d{1,2})\s*[月\-/.]\s*(\d{1,2})(?!\d)")


def parse_birthday(value: str) -> tuple[int, int] | None:
    """支持 1990-03-26 / 3月26日 / 3-26 / 3/26，含「农历/阳历」前缀。"""
    text = (value or "").strip()
    if not text:
        return None
    full = _BIRTH_FULL.search(text)
    if full:
        month, day = int(full.group(2)), int(full.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return month, day
    short = _BIRTH_SHORT.search(text)
    if short:
        month, day = int(short.group(1)), int(short.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return month, day
    return None


def birthdays_soon(conn: sqlite3.Connection, within: int = 30) -> list[dict]:
    """从「生日」字段里捞最近 within 天内过生日的人。"""
    rows = conn.execute(
        "select f.contact_id, f.value, f.quote, c.primary_name, c.last_contact_at"
        " from facts f join contacts c on c.id = f.contact_id"
        " where f.field = '生日' and f.status = 'active' and c.archived = 0"
    ).fetchall()
    today = date.today()
    hits = []
    for row in rows:
        parsed = parse_birthday(row["value"] or "")
        if not parsed:
            continue
        month, day = parsed
        try:
            this_year = date(today.year, month, day)
        except ValueError:
            continue
        nxt = this_year if this_year >= today else date(today.year + 1, month, day)
        days = (nxt - today).days
        if days <= within:
            hits.append(
                {
                    "id": row["contact_id"],
                    "primary_name": row["primary_name"],
                    "value": row["value"],
                    "date": nxt.isoformat(),
                    "days": days,
                    "last_contact_at": row["last_contact_at"],
                }
            )
    hits.sort(key=lambda item: item["days"])
    return hits


def quiet_total(
    conn: sqlite3.Connection, days: int = 90, important_only: bool = False
) -> int:
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    sql = (
        "select count(*) from contacts c"
        " where c.archived = 0 and c.is_demo = 0 and c.tier != 'service'"
        " and (c.quiet_snooze_until is null or c.quiet_snooze_until <= ?)"
        " and c.last_contact_at is not null and c.last_contact_at < ?"
    )
    if important_only:
        sql += " and (c.is_starred = 1 or coalesce(c.relation, 'other') != 'other')"
    return int(conn.execute(sql, (date.today().isoformat(), cutoff)).fetchone()[0])


def quiet_contacts(
    conn: sqlite3.Connection,
    days: int = 90,
    limit: int = 12,
    important_only: bool = False,
) -> list[dict]:
    """很久没联系的人：按星标 → 已设关系 → 近一年内活跃 → 最久未联系排序。"""
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    year_ago = (date.today() - timedelta(days=365)).isoformat()
    sql = (
        "select c.id, c.primary_name, c.last_contact_at, c.follow_cycle_days,"
        " c.is_starred, c.relation,"
        " (select m.text from messages m where m.contact_id = c.id"
        "  order by m.ts desc limit 1) as last_text"
        " from contacts c"
        " where c.archived = 0 and c.is_demo = 0 and c.tier != 'service'"
        " and (c.quiet_snooze_until is null or c.quiet_snooze_until <= ?)"
        " and c.last_contact_at is not null and c.last_contact_at < ?"
    )
    if important_only:
        sql += " and (c.is_starred = 1 or coalesce(c.relation, 'other') != 'other')"
    sql += (
        " order by c.is_starred desc,"
        " case when coalesce(c.relation, 'other') != 'other' then 1 else 0 end desc,"
        " case when c.last_contact_at >= ? then 1 else 0 end desc,"
        " c.last_contact_at asc limit ?"
    )
    rows = conn.execute(
        sql, (date.today().isoformat(), cutoff, year_ago, limit)
    ).fetchall()
    out = []
    for row in rows:
        last = date.fromisoformat(row["last_contact_at"][:10])
        out.append(
            {
                "id": row["id"],
                "primary_name": row["primary_name"],
                "last_contact_at": row["last_contact_at"],
                "days": (date.today() - last).days,
                "has_cycle": bool(row["follow_cycle_days"]),
                "is_starred": bool(row["is_starred"]),
                "relation": row["relation"] or "other",
                "last_text": (row["last_text"] or "")[:40],
            }
        )
    return out


def count_relation_cycle_candidates(conn: sqlite3.Connection) -> int:
    from app.relations import DEFAULT_CYCLES

    rels = tuple(DEFAULT_CYCLES.keys())
    placeholders = ",".join("?" for _ in rels)
    return int(
        conn.execute(
            "select count(*) from contacts"
            " where archived = 0 and is_demo = 0 and tier != 'service'"
            f" and follow_cycle_days is null and relation in ({placeholders})",
            rels,
        ).fetchone()[0]
    )


def apply_relation_default_cycles(conn: sqlite3.Connection) -> int:
    """按关系为尚未设置跟进周期的联系人套用默认周期（不覆盖已有周期）。"""
    from app.relations import DEFAULT_CYCLES

    rels = tuple(DEFAULT_CYCLES.keys())
    placeholders = ",".join("?" for _ in rels)
    rows = conn.execute(
        "select id, relation, last_contact_at from contacts"
        " where archived = 0 and is_demo = 0 and tier != 'service'"
        f" and follow_cycle_days is null and relation in ({placeholders})",
        rels,
    ).fetchall()
    now = _now().isoformat(timespec="seconds")
    updated = 0
    for row in rows:
        days = DEFAULT_CYCLES.get(row["relation"])
        if not days:
            continue
        last = row["last_contact_at"]
        next_due = (
            (datetime.fromisoformat(last) + timedelta(days=days)).isoformat(timespec="seconds")
            if last
            else None
        )
        conn.execute(
            "update contacts set follow_cycle_days = ?, next_due_at = ?, updated_at = ?"
            " where id = ?",
            (days, next_due, now, row["id"]),
        )
        updated += 1
    conn.commit()
    return updated
