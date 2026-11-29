from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timedelta

from app import relations
from app.extract import fields as fmeta
from app.repo import facts as rf
from app.repo import timeline as rt

# 生日只用于提醒，不占「最近值得提的事」主位；称呼不再是自动画像的一部分
STATIC_FIELDS = {"生日", "家乡", "过敏", "称呼偏好", "饮食忌口", "忌讳话题"}


def _ts_num(ts: str) -> float:
    try:
        return datetime.fromisoformat(ts).timestamp()
    except ValueError:
        return 0.0


def _temperature(days: int) -> tuple[str, str]:
    if days <= 7:
        return "recent", "最近很热络"
    if days <= 30:
        return "normal", "有来有往"
    if days <= 90:
        return "cooling", "有点久了"
    return "cold", "很久没聊"


_NOISE = set("。，、？！…—~～ \t[]【】()（）")


def _recent_talk(conn: sqlite3.Connection, contact_id: int, limit: int = 2) -> list[dict]:
    """最近对方说过的、像人话的两句原文，给「见面能接话」用。"""
    rows = conn.execute(
        "select ts, text from messages where contact_id = ?"
        " and sender not in ('me', 'self', '我')"
        " and length(trim(text)) >= 8 order by ts desc limit 20",
        (contact_id,),
    ).fetchall()
    out = []
    for row in rows:
        text = row["text"].strip()
        if not re.search(r"[\u4e00-\u9fff]", text):
            continue
        if sum(1 for ch in text if ch in _NOISE) > len(text) * 0.5:
            continue
        out.append({"date": row["ts"][:10], "text": text[:48]})
        if len(out) == limit:
            break
    return out


def _is_expired(fact: dict, now_iso: str) -> bool:
    return bool(fact.get("valid_until") and fact["valid_until"] < now_iso)


def _quality(
    conn: sqlite3.Connection,
    contact_id: int,
    relation: str,
    alive: list[dict],
    today: date,
) -> dict:
    latest = max(
        (fact["observed_at"] or fact["created_at"] or "" for fact in alive),
        default="",
    )
    age = relations.days_since(latest, today) if latest else None
    level = relations.quality_level(relation, age)
    required = relations.required_fields(relation)
    present = {fact["field"] for fact in alive}
    missing = [field for field in required if field not in present]
    completeness = round(
        sum(1 for field in required if field in present) / len(required), 2
    ) if required else 0.0
    pending = int(
        conn.execute(
            "select count(*) from facts where contact_id = ? and status = 'pending'",
            (contact_id,),
        ).fetchone()[0]
    )
    total = len(alive) + pending
    return {
        "level": level,
        "label": relations.QUALITY_LABELS.get(level or "", ""),
        "max_age_days": relations.window_days(relation),
        "latest_fact_at": latest or None,
        "field_completeness": completeness,
        "missing_fields": missing,
        "pending_ratio": round(pending / total, 2) if total else 0.0,
        "suggest_retry": bool(level in ("stale", "old") or completeness < 0.6),
    }


def build(conn: sqlite3.Connection, contact_id: int) -> dict:
    today = date.today()
    contact_row = conn.execute(
        "select last_contact_at, last_contact_source, relation from contacts where id = ?",
        (contact_id,),
    ).fetchone()
    relation = (contact_row["relation"] if contact_row else None) or relations.DEFAULT_RELATION
    max_age = relations.window_days(relation)

    stats_row = conn.execute(
        "select count(*) as n, min(ts) as first_ts, max(ts) as last_ts,"
        " sum(case when ts >= ? then 1 else 0 end) as recent"
        " from messages where contact_id = ?",
        ((today - timedelta(days=90)).isoformat(), contact_id),
    ).fetchone()
    total = stats_row["n"] or 0
    first_ts = stats_row["first_ts"]
    last_ts = stats_row["last_ts"]
    recent_year = stats_row["recent"] or 0

    days_since = relations.days_since(last_ts, today) if last_ts else None
    years = 0.0
    if first_ts and last_ts:
        try:
            span = datetime.fromisoformat(last_ts) - datetime.fromisoformat(first_ts)
            years = round(span.days / 365, 1)
        except ValueError:
            years = 0.0

    tone, temp_label = _temperature(days_since if days_since is not None else 9999)
    if total == 0:
        line = "还没有聊天记录，先导入或记一笔"
    else:
        parts = []
        if years >= 0.9:
            parts.append(f"认识约 {years:g} 年")
        parts.append(f"{total} 条消息")
        if days_since is not None:
            parts.append("今天刚聊过" if days_since == 0 else f"最近 {days_since} 天前联系")
        parts.append(temp_label)
        line = " · ".join(parts)

    facts = rf.list_facts(conn, contact_id, status="active")
    now_iso = datetime.now().isoformat(timespec="seconds")
    alive = [fact for fact in facts if not _is_expired(fact, now_iso)]
    priorities = relations.moment_fields(relation)
    priority_index = {field: index for index, field in enumerate(priorities)}

    moments: list[dict] = []
    omitted = 0
    for fact in alive:
        field = fact["field"]
        if field in STATIC_FIELDS:
            continue
        ts = fact["observed_at"] or ""
        age = relations.days_since(ts, today) if ts else None
        if age is None or age > max_age:
            omitted += 1
            continue
        if field not in priority_index:
            continue
        moments.append(
            {
                "text": f"{field}：{fact['value']}",
                "date": ts[:10],
                "source": "画像",
                "age_days": age,
                "kind": fmeta.module_of(field),
                "priority": priority_index[field],
                "ts": ts,
            }
        )

    for event in rt.list_events(conn, contact_id, limit=10):
        detail = (event["detail"] or "").strip()
        if not detail:
            continue
        age = relations.days_since(event["ts"], today)
        if age is None or age > max_age:
            omitted += 1
            continue
        label = event["title"] or "记录"
        moments.append(
            {
                "text": f"{label}：{detail}",
                "date": event["ts"][:10],
                "source": "记录",
                "age_days": age,
                "kind": "event",
                "priority": len(priorities),
                "ts": event["ts"],
            }
        )

    moments.sort(key=lambda item: (item["priority"], -_ts_num(item["ts"])))
    moments = [
        {key: value for key, value in item.items() if key not in ("ts", "priority")}
        for item in moments[:3]
    ]

    cautions: list[dict] = []
    for field in relations.caution_fields(relation):
        hit = next((fact for fact in alive if fact["field"] == field), None)
        if hit is None:
            continue
        cautions.append(
            {
                "field": field,
                "value": hit["value"],
                "date": (hit["observed_at"] or "")[:10],
            }
        )
        if len(cautions) == 3:
            break

    if total == 0:
        empty_reason = "no_messages"
    elif not alive:
        empty_reason = "no_facts"
    elif not moments:
        empty_reason = "no_recent_moments"
    else:
        empty_reason = None

    return {
        "relation": relation,
        "relation_label": relations.label(relation),
        "max_age_days": max_age,
        "empty_text": relations.empty_text(relation),
        "recent_talk": _recent_talk(conn, contact_id),
        "summary": {
            "line": line,
            "contact_at": contact_row["last_contact_at"] if contact_row else None,
            "contact_source": contact_row["last_contact_source"] if contact_row else None,
            "message_at": last_ts,
            "tone": tone,
            "messages": total,
            "years": years,
            "days_since_last": days_since,
            "recent_90": recent_year,
        },
        "moments": moments,
        "omitted_old_count": omitted,
        "cautions": cautions,
        "quality": _quality(conn, contact_id, relation, alive, today),
        "empty_reason": empty_reason,
        "has_facts": bool(facts),
    }