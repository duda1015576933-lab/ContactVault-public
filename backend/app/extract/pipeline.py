from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from app.extract.fields import ACTIVE_THRESHOLD, EXTRACT_MODES, FIELDS, is_soft_field
from app.extract.provider import (
    ExtractionError,
    LlmProvider,
    SYSTEM_PROMPT,
    VERIFY_SYSTEM_PROMPT,
    build_system_prompt,
    parse_items,
    parse_keep,
)
from app.repo import facts as rf
from app.repo import messages as rm

MAX_CHARS = 6000
MAX_MESSAGES = 150
OVERLAP_MESSAGES = 6


@dataclass
class ExtractResult:
    chunks: int
    inserted: int
    pending: int
    dropped: int
    messages: int = 0
    cancelled: bool = False
    watermark: str | None = None
    watermark_id: int | None = None
    has_more: bool = False
    remaining: int = 0


def build_chunks(rows: list[dict]) -> list[list[dict]]:
    chunks: list[list[dict]] = []
    current: list[dict] = []
    size = 0
    for row in rows:
        line_len = len(row["text"]) + 40
        if current and (size + line_len > MAX_CHARS or len(current) >= MAX_MESSAGES):
            chunks.append(current)
            current, size = [], 0
        current.append(row)
        size += line_len
    if current:
        chunks.append(current)
    return chunks


def _render_lines(rows: list[dict]) -> str:
    who = {"me": "我", "them": "对方"}
    return "\n".join(
        f"[{row['ts']}] {who.get(row['sender'], row['sender'])}: {row['text']}" for row in rows
    )


def _render(
    chunk: list[dict],
    context_rows: list[dict] | None = None,
    known_lines: list[str] | None = None,
) -> str:
    body = _render_lines(chunk)
    if not context_rows and not known_lines:
        return body
    sections: list[str] = []
    if known_lines:
        sections.append(
            "【已知档案（已有且未变化的内容不要重复输出；仅输出新增、变更或更具体的事实）】\n"
            + "\n".join(known_lines)
        )
    if context_rows:
        sections.append(
            "【上文参考（仅用于理解语境，不要从这里抽取或引用）】\n"
            + _render_lines(context_rows)
        )
        sections.append("【本段待抽取对话】\n" + body)
    else:
        sections.append(body)
    return "\n\n".join(sections)


ME_SENDERS = {"me", "self", "我"}


def _locate(quote: str, chunk: list[dict]) -> dict | None:
    """找到引文所在的那条消息；优先对方说的，短引文要求唯一命中。"""
    if len(quote.strip()) < 4:
        return None
    hits = [row for row in chunk if quote in row["text"]]
    if not hits:
        return None
    theirs = [row for row in hits if row["sender"] not in ME_SENDERS]
    pool = theirs or hits
    if len(pool) > 1 and len({row["text"] for row in pool}) > 1:
        # 双方都说过同一句，且不是同一条消息：取最靠后（离切片末尾最近）的那条
        return pool[-1]
    return pool[-1]


def _validate(
    items: list[dict], chunk: list[dict], *, include_soft: bool = True
) -> list[dict]:
    valid: list[dict] = []
    for item in items:
        field = str(item.get("field", "")).strip()
        value = str(item.get("value", "")).strip()
        quote = str(item.get("quote", "")).strip()
        if field not in FIELDS or not value or not quote:
            continue
        if not include_soft and is_soft_field(field):
            continue
        if field == "称呼偏好":
            # 「我是X」经常是玩梗/翻译/角色扮演，且「被叫X」多半是对方在叫我；
            # 称呼以通讯录名和手动备注为准，不自动抽取。
            continue
        source = _locate(quote, chunk)
        if source is None:
            continue
        if source["sender"] in ME_SENDERS:
            # 「我」说的话只作上下文，不能记到对方档案里
            continue
        text = source["text"]
        if "你" in text and "我" not in text and any(
            marker in text for marker in ("你要", "你会", "你可以", "你继续", "你去", "你打算", "你想")
        ):
            # 对方在说我，不是在说他自己
            continue
        if text.rstrip().endswith(("?", "？")) and "我" not in text:
            # 单纯提问不是事实
            continue
        try:
            confidence = float(item.get("confidence", 0.8))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        valid.append(
            {
                "field": field,
                "value": value,
                "quote": quote,
                "confidence": confidence,
                "observed_at": source["ts"],
                "message_id": source["id"],
            }
        )
    return valid


DEFAULT_BATCH = 500
SECONDS_PER_CHUNK = {"ollama": 20.0, "cloud": 4.0}

# 这些字段最容易被单句误读、玩笑或上下文反转带偏，抽完后再用前后对话复核一次
VERIFY_FIELDS = frozenset(
    {
        "称呼偏好",
        "家庭成员",
        "所在城市",
        "家乡",
        "职业",
        "公司",
        "职位",
        "生日",
        "健康状况",
        "宠物",
        "忌讳话题",
        "价值偏好",
        "审美偏好",
        "饮食忌口",
        "送礼线索",
    }
)
VERIFY_CONTEXT = 5


def _verify_facts(
    provider: LlmProvider,
    chunk: list[dict],
    facts: list[dict],
    context_rows: list[dict] | None = None,
) -> list[dict]:
    """把容易误读的字段拿回原对话里复核；复核失败时保留原结果，避免整段丢失。"""
    risky = [(index, fact) for index, fact in enumerate(facts) if fact["field"] in VERIFY_FIELDS]
    if not risky:
        return facts

    full_context = [*(context_rows or []), *chunk]
    index_by_id = {row["id"]: index for index, row in enumerate(full_context)}
    sections: list[str] = []
    numbering: dict[int, int] = {}
    unverifiable: set[int] = set()
    number = 1
    for index, fact in risky:
        source_index = index_by_id.get(fact["message_id"])
        if source_index is None:
            unverifiable.add(index)
            continue
        low = max(0, source_index - VERIFY_CONTEXT)
        high = min(len(full_context), source_index + VERIFY_CONTEXT + 1)
        lines = []
        for position in range(low, high):
            who = "我" if full_context[position]["sender"] in ME_SENDERS else "对方"
            mark = ">> " if position == source_index else ""
            lines.append(f"{mark}{who}: {full_context[position]['text']}")
        numbering[number] = index
        sections.append(
            f"候选 {number}\n字段：{fact['field']}\n值：{fact['value']}\n"
            f"原文：{fact['quote']}\n上下文：\n" + "\n".join(lines)
        )
        number += 1

    if not sections:
        return facts
    try:
        raw = provider.complete(VERIFY_SYSTEM_PROMPT, "\n\n".join(sections))
        keep = parse_keep(raw)
    except Exception:  # noqa: BLE001
        return facts

    approved = {numbering[item] for item in keep if item in numbering}
    return [
        fact
        for index, fact in enumerate(facts)
        if fact["field"] not in VERIFY_FIELDS
        or index in approved
        or index in unverifiable
    ]


def _fetch_context_before(
    conn: sqlite3.Connection,
    contact_id: int,
    first_row: dict,
    limit: int = OVERLAP_MESSAGES,
) -> list[dict]:
    """取首条待抽消息之前紧邻的几条对话，供增量续抽首片获得前文语境。"""
    if limit <= 0:
        return []
    rows = conn.execute(
        "select id, ts, sender, text from messages"
        " where contact_id = ? and (ts < ? or (ts = ? and id < ?))"
        " order by ts desc, id desc limit ?",
        (contact_id, first_row["ts"], first_row["ts"], first_row["id"], limit),
    ).fetchall()
    return [dict(row) for row in reversed(rows)]


def _fetch_rows(
    conn: sqlite3.Connection,
    contact_id: int,
    after_ts: str | None = None,
    after_id: int | None = None,
    limit: int | None = None,
    inclusive: bool = False,
) -> list[dict]:
    """按时间正序取消息；after_ts 是排他的水位，after_id 用于同一秒内继续。"""
    sql = "select id, ts, sender, text from messages where contact_id = ?"
    params: list[object] = [contact_id]
    if after_ts and after_id is None and inclusive:
        # 老水位没有 id：从 >= 水位开始，宁可重复（facts 去重兜底）也不漏
        sql += " and ts >= ?"
        params.append(after_ts)
    elif after_ts and after_id is not None:
        sql += " and (ts > ? or (ts = ? and id > ?))"
        params.extend([after_ts, after_ts, after_id])
    elif after_ts:
        sql += " and ts > ?"
        params.append(after_ts)
    sql += " order by ts asc, id asc"
    if limit:
        sql += " limit ?"
        params.append(limit)
    return [dict(row) for row in conn.execute(sql, params)]


def count_rows(
    conn: sqlite3.Connection,
    contact_id: int,
    since: str | None = None,
    since_id: int | None = None,
) -> int:
    sql = "select count(*) as n from messages where contact_id = ?"
    params: list[object] = [contact_id]
    if since and since_id is not None:
        sql += " and (ts > ? or (ts = ? and id > ?))"
        params.extend([since, since, since_id])
    elif since:
        sql += " and ts >= ?"
        params.append(since)
    return int(conn.execute(sql, params).fetchone()["n"])


def _resolve_window(
    conn: sqlite3.Connection,
    contact_id: int,
    since: str | None,
    limit: int | None,
    full: bool,
    allow_fallback: bool = True,
    since_id: int | None = None,
) -> tuple[str | None, int, int]:
    """返回（生效起点，总量，本次窗口大小）。since 之后没消息时退回最近 limit 条。"""
    total = count_rows(conn, contact_id, since, since_id)
    if total == 0 and since and allow_fallback:
        since, since_id = None, None
        total = count_rows(conn, contact_id, None)
    window = total if full else min(limit or total, total)
    return since, total, window


def estimate(
    conn: sqlite3.Connection,
    contact_id: int,
    since: str | None,
    limit: int | None,
    full: bool = False,
    provider_kind: str = "ollama",
    allow_fallback: bool = True,
    since_id: int | None = None,
) -> dict:
    since, total, window = _resolve_window(
        conn, contact_id, since, limit, full, allow_fallback, since_id
    )
    rows = _fetch_rows(
        conn,
        contact_id,
        after_ts=since,
        after_id=since_id,
        limit=window,
        inclusive=since is not None and since_id is None,
    )
    chunks = build_chunks(rows) if rows else []
    chars = sum(len(row["text"]) for row in rows)
    per_chunk = SECONDS_PER_CHUNK.get(provider_kind, 4.0)
    est_min = int(len(chunks) * per_chunk * 0.8)
    est_max = int(len(chunks) * per_chunk * 1.4)
    if provider_kind == "ollama" and chunks:
        est_min += 60
        est_max += 150
    all_messages = int(
        conn.execute(
            "select count(*) from messages where contact_id = ?", (contact_id,)
        ).fetchone()[0]
    )
    return {
        "messages": window,
        "total_messages": total,
        "all_messages": all_messages,
        "window_total": total,
        "covered_messages": window,
        "coverage": round(window / total, 3) if total else 0.0,
        "chunks": len(chunks),
        "chars": chars,
        "est_tokens": int(chars * 0.95),
        "est_seconds": est_max,
        "est_seconds_min": est_min,
        "est_seconds_max": est_max,
        "provider_kind": provider_kind,
        "since": since,
        "limit": limit,
        "full": full,
        "has_more": window < total,
        "remaining": total - window,
        "cold_start": provider_kind == "ollama",
    }


def run(
    conn: sqlite3.Connection,
    contact_id: int,
    provider: LlmProvider,
    since: str | None = None,
    limit: int | None = None,
    full: bool = False,
    progress=None,
    allow_fallback: bool = True,
    since_id: int | None = None,
    mode: str = "full",
) -> ExtractResult:
    """抽取一个窗口：时间正序，水位=实际处理完的最后一条，不会跳过任何消息。

    full=True 时内部按 batch 连续处理到没有更多消息。
    mode='facts_only' 跳过 8 类软偏好字段；mode='full' 抽取全部词典字段。
    """
    if mode not in EXTRACT_MODES:
        raise ExtractionError(f"不支持的抽取模式：{mode}")
    include_soft = mode != "facts_only"
    system_prompt = SYSTEM_PROMPT if include_soft else build_system_prompt(False)

    since, total, window = _resolve_window(
        conn, contact_id, since, limit, full, allow_fallback, since_id
    )
    if window == 0:
        raise ExtractionError("这段时间没有可抽取的聊天记录")

    known_lines = rf.active_summary_lines(conn, contact_id)
    known_chars = sum(len(line) + 1 for line in known_lines)
    prev_tail: list[dict] = []
    bootstrapped_ctx = False

    batch_size = limit or DEFAULT_BATCH
    after_ts: str | None = since
    after_id: int | None = since_id
    inclusive = since is not None and since_id is None
    inserted = pending = dropped = covered = chunks_done = 0
    total_chunks_est = max(1, -(-window // 100))
    watermark_ts: str | None = None
    watermark_id: int | None = None
    cancelled = False

    while covered < window and not cancelled:
        take = min(batch_size, window - covered)
        rows = _fetch_rows(
            conn,
            contact_id,
            after_ts,
            after_id,
            take,
            inclusive=inclusive and covered == 0,
        )
        if not rows:
            break
        if not bootstrapped_ctx and after_ts is not None:
            prev_tail = _fetch_context_before(conn, contact_id, rows[0])
        bootstrapped_ctx = True
        for chunk in build_chunks(rows):
            if progress is not None and progress(chunks_done, total_chunks_est, covered) is False:
                cancelled = True
                break
            raw = provider.complete(
                system_prompt, _render(chunk, prev_tail, known_lines)
            )
            items = parse_items(raw)
            validated = _validate(items, chunk, include_soft=include_soft)
            for fact in _verify_facts(provider, chunk, validated, context_rows=prev_tail):
                status = "active" if fact["confidence"] >= ACTIVE_THRESHOLD else "pending"
                new_id = rf.insert_fact(
                    conn,
                    contact_id,
                    fact["field"],
                    fact["value"],
                    fact["confidence"],
                    fact["quote"],
                    fact["observed_at"],
                    status,
                    fact["message_id"],
                )
                if new_id is None:
                    dropped += 1
                elif status == "pending":
                    pending += 1
                else:
                    inserted += 1
                    line = f"{fact['field']}：{fact['value']}"
                    if known_chars + len(line) + 1 <= 400 and line not in known_lines:
                        known_lines.append(line)
                        known_chars += len(line) + 1
            prev_tail = chunk[-OVERLAP_MESSAGES:]
            chunks_done += 1
            covered += len(chunk)
            watermark_ts = chunk[-1]["ts"]
            watermark_id = chunk[-1]["id"]
        last = rows[-1]
        after_ts, after_id = last["ts"], last["id"]
        if not full:
            break

    remaining = max(0, total - covered)
    return ExtractResult(
        chunks=chunks_done,
        inserted=inserted,
        pending=pending,
        dropped=dropped,
        messages=covered,
        cancelled=cancelled,
        watermark=watermark_ts,
        watermark_id=watermark_id,
        has_more=remaining > 0,
        remaining=remaining,
    )


def extract_note(
    conn: sqlite3.Connection,
    contact_id: int,
    event_id: int,
    text: str,
    ts: str,
    provider: LlmProvider,
    mode: str = "facts_only",
) -> dict:
    """从单条手动记录或录音转写中提炼画像要点（source_type='note'）。"""
    if mode not in EXTRACT_MODES:
        raise ExtractionError(f"不支持的抽取模式：{mode}")
    include_soft = mode != "facts_only"
    system_prompt = SYSTEM_PROMPT if include_soft else build_system_prompt(False)
    known_lines = rf.active_summary_lines(conn, contact_id)
    chunk = [{"id": event_id, "ts": ts, "sender": "them", "text": text}]
    raw = provider.complete(system_prompt, _render(chunk, None, known_lines))
    items = parse_items(raw)
    validated = _validate(items, chunk, include_soft=include_soft)
    inserted = pending = dropped = 0
    for fact in validated:
        status = "active" if fact["confidence"] >= ACTIVE_THRESHOLD else "pending"
        new_id = rf.insert_fact(
            conn,
            contact_id,
            fact["field"],
            fact["value"],
            fact["confidence"],
            fact["quote"],
            fact["observed_at"],
            status,
            event_id,
            source_type="note",
        )
        if new_id is None:
            dropped += 1
        elif status == "pending":
            pending += 1
        else:
            inserted += 1
    return {"inserted": inserted, "pending": pending, "dropped": dropped}
