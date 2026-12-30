from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from datetime import datetime

from app.models import Contact, contact_from_row


SERVICE_KEYWORDS = (
    "顺丰", "快递", "驿站", "打印", "复印", "客服", "助手", "小助手", "文件传输",
    "瑞幸", "外卖", "骑手", "商家", "店家", "门店", "超市", "便利店", "银行",
    "营业厅", "官方", "通知", "公众号", "电玩", "电竞馆", "网吧", "前台", "售后",
    "机器人", "自动回复", "bot", "服务号", "小程序", "直播", "代购", "中介",
    "房产", "家装", "装修", "贷款", "保险", "招生", "培训班", "微商", "客服中心",
)


def guess_tier(name: str) -> str:
    """粗分层：明显是商家/服务号的直接标 service，其余留给用户星标。"""
    low = (name or "").strip().lower()
    if not low:
        return "service"
    if any(keyword in low for keyword in SERVICE_KEYWORDS):
        return "service"
    if low.startswith("wxid_") or low in {"chat_utf8", "filehelper"}:
        return "service"
    return "unknown"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def create_contact(conn: sqlite3.Connection, name: str, aliases: Iterable[str] = ()) -> int:
    now = _now()
    cur = conn.execute(
        "insert into contacts(primary_name, aliases_json, tags_json, tier, created_at, updated_at)"
        " values (?, ?, '[]', ?, ?, ?)",
        (name, json.dumps(list(aliases), ensure_ascii=False), guess_tier(name), now, now),
    )
    conn.commit()
    return int(cur.lastrowid)


def find_contact(conn: sqlite3.Connection, name: str) -> int | None:
    row = conn.execute(
        "select id from contacts where primary_name = ?"
        " or exists (select 1 from json_each(contacts.aliases_json) where value = ?)"
        " order by id limit 1",
        (name, name),
    ).fetchone()
    return int(row["id"]) if row else None


def find_contact_by_wechat_id(conn: sqlite3.Connection, wechat_id: str) -> int | None:
    row = conn.execute("select id from contacts where wechat_id = ? limit 1", (wechat_id,)).fetchone()
    return int(row["id"]) if row else None


def set_wechat_id(conn: sqlite3.Connection, contact_id: int, wechat_id: str) -> None:
    conn.execute(
        "update contacts set wechat_id = ?, updated_at = ? where id = ?",
        (wechat_id, _now(), contact_id),
    )
    conn.commit()


def add_alias(conn: sqlite3.Connection, contact_id: int, alias: str) -> None:
    row = conn.execute("select aliases_json from contacts where id = ?", (contact_id,)).fetchone()
    aliases = json.loads(row["aliases_json"] or "[]")
    if alias not in aliases:
        aliases.append(alias)
    conn.execute(
        "update contacts set aliases_json = ?, updated_at = ? where id = ?",
        (json.dumps(aliases, ensure_ascii=False), _now(), contact_id),
    )
    conn.commit()


def get_contact(conn: sqlite3.Connection, contact_id: int) -> Contact | None:
    row = conn.execute("select * from contacts where id = ?", (contact_id,)).fetchone()
    return contact_from_row(row) if row else None


def _filter_sql(view: str | None, include_demo: bool = False) -> str:
    demo = "" if include_demo else " and is_demo = 0"
    if view == "archived":
        return " and archived = 1"
    if view == "starred":
        return " and is_starred = 1 and archived = 0" + demo
    if view == "service":
        return " and tier = 'service' and archived = 0" + demo
    if view == "pending":
        return (
            " and exists (select 1 from facts f where f.contact_id = contacts.id"
            " and f.status = 'pending') and archived = 0" + demo
        )
    if view == "all":
        return " and archived = 0" + demo
    return " and tier != 'service' and archived = 0" + demo


def list_contacts(
    conn: sqlite3.Connection,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
    view: str | None = "people",
    include_demo: bool = False,
    sort: str = "recent",
    tag: str | None = None,
    relation: str | None = None,
) -> list[Contact]:
    sql = (
        "select contacts.*,"
        " (select count(*) from messages m where m.contact_id = contacts.id) as message_count,"
        " (select count(*) from facts f where f.contact_id = contacts.id and f.status = 'active')"
        " as fact_count,"
        " (select m.text from messages m where m.contact_id = contacts.id"
        "  and trim(m.text) != '' order by m.ts desc, m.id desc limit 1) as last_text"
        " from contacts where 1 = 1" + _filter_sql(view, include_demo)
    )
    params: list[object] = []
    if tag:
        sql += " and exists (select 1 from json_each(contacts.tags_json) where value = ?)"
        params.append(tag)
    if relation:
        sql += " and coalesce(contacts.relation, 'other') = ?"
        params.append(relation)
    if q:
        sql += (
            " and (primary_name like ? or exists"
            " (select 1 from json_each(contacts.aliases_json) where value like ?))"
        )
        params.extend([f"%{q}%", f"%{q}%"])
    order = {
        "name": "is_starred desc, primary_name collate nocase asc, id asc",
        "messages": "is_starred desc, message_count desc, id desc",
        "due": "is_starred desc, coalesce(next_due_at, '9999') asc, id desc",
        "stale": "is_starred desc,"
        " case when last_contact_at is null then 0 else 1 end asc,"
        " coalesce(last_contact_at, '') asc, id asc",
        "starred": "is_starred desc, coalesce(last_contact_at, '') desc, id desc",
    }.get(sort, "is_starred desc, coalesce(last_contact_at, '') desc, id desc")
    sql += f" order by {order} limit ? offset ?"
    params.extend([limit, offset])
    return [contact_from_row(r) for r in conn.execute(sql, params)]


def delete_contact(conn: sqlite3.Connection, contact_id: int, purge_messages: bool = True) -> bool:
    row = conn.execute("select id from contacts where id = ?", (contact_id,)).fetchone()
    if row is None:
        return False
    if purge_messages:
        conn.execute(
            "delete from messages_fts where message_id in"
            " (select id from messages where contact_id = ?)",
            (contact_id,),
        )
        conn.execute("delete from messages where contact_id = ?", (contact_id,))
    conn.execute("delete from contacts where id = ?", (contact_id,))
    conn.commit()
    return True

def view_counts(conn: sqlite3.Connection, include_demo: bool = False) -> dict:
    counts = {
        view: count_contacts(conn, None, view, include_demo)
        for view in ("people", "starred", "pending", "service", "archived")
    }
    demo = "" if include_demo else " and c.is_demo = 0"
    counts["untouched"] = int(
        conn.execute(
            "select count(*) from contacts c where c.archived = 0 and c.tier != 'service'"
            + demo
            + " and not exists (select 1 from facts f where f.contact_id = c.id)"
        ).fetchone()[0]
    )
    return counts


def count_contacts(
    conn: sqlite3.Connection,
    q: str | None = None,
    view: str | None = "people",
    include_demo: bool = False,
    tag: str | None = None,
    relation: str | None = None,
) -> int:
    sql = "select count(*) as n from contacts where 1 = 1" + _filter_sql(view, include_demo)
    params: list[object] = []
    if tag:
        sql += " and exists (select 1 from json_each(contacts.tags_json) where value = ?)"
        params.append(tag)
    if relation:
        sql += " and coalesce(contacts.relation, 'other') = ?"
        params.append(relation)
    if q:
        sql += (
            " and (primary_name like ? or exists"
            " (select 1 from json_each(contacts.aliases_json) where value like ?))"
        )
        params.extend([f"%{q}%", f"%{q}%"])
    return int(conn.execute(sql, params).fetchone()["n"])


def set_relation(
    conn: sqlite3.Connection,
    contact_id: int,
    relation: str,
    source: str = "manual",
) -> None:
    conn.execute(
        "update contacts set relation = ?, relation_source = ?, updated_at = ? where id = ?",
        (relation, source, _now(), contact_id),
    )
    conn.commit()


def set_archived(conn: sqlite3.Connection, contact_id: int, archived: bool) -> None:
    conn.execute(
        "update contacts set archived = ?, updated_at = ? where id = ?",
        (1 if archived else 0, _now(), contact_id),
    )
    conn.commit()


def set_demo(conn: sqlite3.Connection, contact_id: int, is_demo: bool = True) -> None:
    conn.execute(
        "update contacts set is_demo = ? where id = ?", (1 if is_demo else 0, contact_id)
    )
    conn.commit()


def set_flags(
    conn: sqlite3.Connection,
    contact_id: int,
    is_starred: int | None = None,
    tier: str | None = None,
) -> None:
    sets = ["updated_at = ?"]
    params: list[object] = [_now()]
    if is_starred is not None:
        sets.append("is_starred = ?")
        params.append(1 if is_starred else 0)
    if tier is not None:
        sets.append("tier = ?")
        params.append(tier)
    params.append(contact_id)
    conn.execute(
        "update contacts set " + ", ".join(sets) + " where id = ?", params
    )
    conn.commit()


def set_extracted_until(
    conn: sqlite3.Connection, contact_id: int, ts: str, message_id: int | None = None
) -> None:
    """水位带消息 id，避免同一秒多条消息在跨任务时被跳过。"""
    if not ts:
        return
    conn.execute(
        "update contacts set extracted_until = ?, extracted_until_id = ? where id = ? and"
        " (extracted_until is null or extracted_until < ?"
        "  or (extracted_until = ? and coalesce(extracted_until_id, 0) < ?))",
        (ts, message_id, contact_id, ts, ts, message_id or 0),
    )
    conn.commit()


def get_extracted_until(conn: sqlite3.Connection, contact_id: int) -> str | None:
    return get_watermark(conn, contact_id)[0]


def get_watermark(conn: sqlite3.Connection, contact_id: int) -> tuple[str | None, int | None]:
    row = conn.execute(
        "select extracted_until, extracted_until_id from contacts where id = ?", (contact_id,)
    ).fetchone()
    if row is None:
        return None, None
    return row["extracted_until"], row["extracted_until_id"]


def snooze(conn: sqlite3.Connection, contact_id: int, days: int) -> str | None:
    from datetime import date, timedelta

    if days <= 0:
        conn.execute("update contacts set quiet_snooze_until = null where id = ?", (contact_id,))
        conn.commit()
        return None
    until = (date.today() + timedelta(days=days)).isoformat()
    conn.execute(
        "update contacts set quiet_snooze_until = ? where id = ?", (until, contact_id)
    )
    conn.commit()
    return until
