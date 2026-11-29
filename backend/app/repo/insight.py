from __future__ import annotations

import sqlite3
from datetime import date, datetime

from app import relations
from app.repo import facts as rf
from app.repo import followups as rfu


def coverage(conn: sqlite3.Connection, contact_id: int) -> dict:
    """画像覆盖到哪、之后还有多少消息没抽。"""
    today = date.today()
    row = conn.execute(
        "select count(*) as total, min(ts) as first_ts, max(ts) as last_ts"
        " from messages where contact_id = ?",
        (contact_id,),
    ).fetchone()
    latest_fact = conn.execute(
        "select max(observed_at) as ts from facts"
        " where contact_id = ? and status = 'active' and observed_at is not null",
        (contact_id,),
    ).fetchone()["ts"]
    pending_messages = 0
    if row["total"]:
        if latest_fact:
            pending_messages = int(
                conn.execute(
                    "select count(*) from messages where contact_id = ? and ts > ?",
                    (contact_id, latest_fact),
                ).fetchone()[0]
            )
        else:
            pending_messages = int(row["total"])
    return {
        "latest_fact_at": latest_fact,
        "latest_fact_days_ago": relations.days_since(latest_fact, today),
        "newest_message_at": row["last_ts"],
        "total_messages": int(row["total"] or 0),
        "messages_since_fact": pending_messages,
        "needs_extract": pending_messages > 0,
        "suggested_limit": min(500, max(pending_messages, 0)),
    }


def _phrase(value: str) -> str:
    text = (value or "").strip()
    for prefix in ("自称", "被叫", "有", "是"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
    return text.strip("，。；; ")


def _birthday_suggestion(alive: list[dict], today: date) -> dict | None:
    fact = next((item for item in alive if item["field"] == "生日"), None)
    if fact is None:
        return None
    parsed = rfu.parse_birthday(fact["value"] or "")
    if not parsed:
        return None
    month, day = parsed
    try:
        next_at = date(today.year, month, day)
    except ValueError:
        return None
    if next_at < today:
        next_at = date(today.year + 1, month, day)
    days = (next_at - today).days
    if days > 7:
        return None
    if days == 0:
        text = "今天是生日，直接说句生日快乐最稳。"
    else:
        text = f"{days} 天后是生日，可以提前问候一句。"
    return {"text": text, "kind": "birthday", "source_fact": fact["id"]}


def suggest(conn: sqlite3.Connection, contact_id: int) -> list[dict]:
    """用关系窗口内的事实拼 0–2 句自然开场；没有就返回空，不硬套字段名。"""
    today = date.today()
    row = conn.execute(
        "select relation, last_contact_at from contacts where id = ?", (contact_id,)
    ).fetchone()
    relation = (row["relation"] if row else None) or relations.DEFAULT_RELATION
    max_age = relations.window_days(relation)
    last_contact_days = relations.days_since(row["last_contact_at"] if row else None, today)

    now_iso = datetime.now().isoformat(timespec="seconds")
    facts = rf.list_facts(conn, contact_id, status="active")
    alive = [
        fact
        for fact in facts
        if not (fact.get("valid_until") and fact["valid_until"] < now_iso)
    ]
    fresh = []
    for fact in alive:
        age = relations.days_since(fact["observed_at"], today)
        if age is not None and age <= max_age:
            fresh.append(fact)
    by_field = {fact["field"]: fact for fact in fresh}

    out: list[dict] = []

    def add(field: str, text: str, kind: str) -> None:
        fact = by_field.get(field)
        if fact is None or len(out) >= 2:
            return
        out.append({"text": text, "kind": kind, "source_fact": fact["id"]})

    birthday = _birthday_suggestion(alive, today)
    if birthday and len(out) < 2:
        out.append(birthday)

    if relation == "family":
        health = by_field.get("健康状况")
        if health:
            add(
                "健康状况",
                f"上次提到{_phrase(health['value'])}，现在好些了吗？",
                "health",
            )
        member = by_field.get("家庭成员")
        if member:
            add("家庭成员", f"{_phrase(member['value'])}最近怎么样？", "family")
        if not out and last_contact_days is not None and last_contact_days > 90:
            out.append(
                {
                    "text": "很久没聊，可以问一句家里最近怎么样。",
                    "kind": "family",
                    "source_fact": None,
                }
            )
    elif relation == "friend":
        plan = by_field.get("近期计划")
        if plan:
            add("近期计划", f"你上次说{_phrase(plan['value'])}，后来去了吗？", "plan")
        busy = by_field.get("正在忙的事")
        if busy:
            add("正在忙的事", f"最近{_phrase(busy['value'])}还顺利吗？", "busy")
        activity = by_field.get("活动偏好")
        if activity:
            add("活动偏好", f"最近还在{_phrase(activity['value'])}吗？", "activity")
    elif relation == "colleague":
        career = by_field.get("职业") or by_field.get("职位") or by_field.get("公司")
        if career:
            add(career["field"], f"上次提到{_phrase(career['value'])}，最近进展怎么样？", "work")
        plan = by_field.get("近期计划")
        if plan:
            add("近期计划", f"你上次说{_phrase(plan['value'])}，后来顺利吗？", "plan")
    elif relation == "client":
        company = by_field.get("公司")
        if company:
            add("公司", f"{_phrase(company['value'])}那边最近怎么样？", "company")
        plan = by_field.get("近期计划")
        if plan:
            add("近期计划", f"上次提到{_phrase(plan['value'])}，现在推进到哪一步了？", "plan")
    else:
        plan = by_field.get("近期计划")
        if plan:
            add("近期计划", f"你上次说{_phrase(plan['value'])}，后来顺利吗？", "plan")
        busy = by_field.get("正在忙的事")
        if busy:
            add("正在忙的事", f"最近{_phrase(busy['value'])}还顺利吗？", "busy")

    return out[:2]