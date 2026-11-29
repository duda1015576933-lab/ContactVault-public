from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import db
from app.api.contacts import get_conn
from app.extract import factory, pipeline, tasks
from app.extract.provider import ExtractionError, LlmProvider
from app.repo import brief as rbrief
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import insight

router = APIRouter(prefix="/api", tags=["extract"])

_PROVIDER: LlmProvider | None = None

DEFAULT_MONTHS = 12
DEFAULT_MAX_MESSAGES = 500


class ExtractBody(BaseModel):
    months: int | None = DEFAULT_MONTHS
    max_messages: int | None = DEFAULT_MAX_MESSAGES
    full: bool = False
    provider: str | None = None  # ollama / cloud，留空按设置
    since: str | None = None  # 指定起点（补抽画像空档用）


def set_provider(provider: LlmProvider | None) -> None:
    global _PROVIDER
    _PROVIDER = provider
    factory.set_override(provider)


def get_provider() -> LlmProvider:
    if _PROVIDER is not None:
        return _PROVIDER
    with db.connect() as conn:
        return factory.build_provider(conn)


def finalize_extraction(conn: sqlite3.Connection, contact_id: int, result) -> None:
    """水位只推进到本次真正处理完的最后一条消息（带消息 id，避免同秒漏抽）。"""
    if result.messages and result.watermark:
        rc.set_extracted_until(
            conn, contact_id, result.watermark, getattr(result, "watermark_id", None)
        )


def _window(
    conn: sqlite3.Connection, contact_id: int, body: ExtractBody
) -> tuple[str | None, int | None, int | None, bool]:
    """算出抽取起点与是否允许回退。

    增量（有水位）只抽水位之后的，没有就明确「没有新消息」；按月份窗口的才允许回退。
    """
    if body.since:
        return body.since, None, body.max_messages, False
    if body.full:
        return None, None, body.max_messages, False
    watermark, watermark_id = rc.get_watermark(conn, contact_id)
    if watermark:
        return watermark, watermark_id, body.max_messages, False
    if not body.months:
        return None, None, body.max_messages, False
    start = date.today() - timedelta(days=30 * (body.months or DEFAULT_MONTHS))
    return f"{start.isoformat()}T00:00:00", None, body.max_messages, True


@router.get("/extract/contacts/{contact_id}/estimate")
def estimate(
    contact_id: int,
    months: int | None = DEFAULT_MONTHS,
    max_messages: int | None = DEFAULT_MAX_MESSAGES,
    full: bool = False,
    provider: str | None = None,
    conn: sqlite3.Connection = Depends(get_conn),
):
    if rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    body = ExtractBody(months=months, max_messages=max_messages, full=full, provider=provider)
    since, since_id, limit, allow_fallback = _window(conn, contact_id, body)
    cfg0 = factory.read_config(conn)
    kind = body.provider or cfg0["kind"]
    data = pipeline.estimate(
        conn,
        contact_id,
        since,
        limit,
        full=body.full,
        provider_kind=kind,
        allow_fallback=allow_fallback,
        since_id=since_id,
    )
    data["watermark"] = rc.get_extracted_until(conn, contact_id)
    cfg = factory.read_config(conn)
    kind = body.provider or cfg["kind"]
    host = urlparse(cfg["base_url"]).netloc or cfg["base_url"]
    data["provider"] = {
        "kind": kind,
        "host": host if kind == factory.KIND_CLOUD else "本机 Ollama",
        "model": cfg["model"] if kind == factory.KIND_CLOUD else cfg["ollama_model"],
        "default_kind": cfg["kind"],
    }
    return data


@router.post("/extract/contacts/{contact_id}")
def extract(
    contact_id: int,
    body: ExtractBody | None = None,
    conn: sqlite3.Connection = Depends(get_conn),
):
    body = body or ExtractBody()
    if rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    if pipeline.count_rows(conn, contact_id) == 0:
        raise HTTPException(status_code=400, detail="没有可抽取的聊天记录")
    since, since_id, limit, allow_fallback = _window(conn, contact_id, body)
    if (
        since
        and not allow_fallback
        and pipeline.count_rows(conn, contact_id, since, since_id) == 0
    ):
        return {
            "chunks": 0,
            "inserted": 0,
            "pending": 0,
            "dropped": 0,
            "messages": 0,
            "cancelled": False,
            "has_more": False,
            "remaining": 0,
        }
    try:
        provider_impl = (
            factory.build_choice(conn, body.provider) if body.provider or _PROVIDER is None else get_provider()
        )
        result = pipeline.run(
            conn,
            contact_id,
            provider_impl,
            since=since,
            limit=limit,
            full=body.full,
            allow_fallback=allow_fallback,
            since_id=since_id,
        )
    except ExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finalize_extraction(conn, contact_id, result)
    return {
        "chunks": result.chunks,
        "inserted": result.inserted,
        "pending": result.pending,
        "dropped": result.dropped,
        "messages": result.messages,
        "cancelled": result.cancelled,
        "has_more": result.has_more,
        "remaining": result.remaining,
    }


@router.post("/extract/tasks/contacts/{contact_id}")
def start_task(
    contact_id: int,
    body: ExtractBody | None = None,
    conn: sqlite3.Connection = Depends(get_conn),
):
    body = body or ExtractBody()
    if rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    since, since_id, limit, allow_fallback = _window(conn, contact_id, body)
    return tasks.start(
        contact_id, since, limit, body.provider, body.full, allow_fallback, since_id
    )


@router.get("/extract/tasks/{task_id}")
def task_status(task_id: str):
    task = tasks.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@router.get("/extract/tasks")
def task_recent(limit: int = 20):
    return {"items": tasks.recent(limit), **tasks.queue_snapshot()}


class BatchBody(BaseModel):
    ids: list[int] | None = None
    max_messages: int | None = 500
    provider: str | None = None
    only_pending: bool = True
    limit: int = 20
    sort: str = "pending"


@router.post("/extract/batch")
def extract_batch(body: BatchBody | None = None, conn: sqlite3.Connection = Depends(get_conn)):
    """批量排队抽取：一次只跑一个，其余在队列里等。

    不传 ids 时按「还没有画像 + 有消息」自动取前 limit 位（按消息数升序，
    让每个人都能先跑一轮，而不是永远卡在最大的几个人身上）。
    """
    body = body or BatchBody()
    ids = list(body.ids or [])
    if not ids:
        sql = (
            "select c.id from contacts c"
            " where c.archived = 0 and c.is_demo = 0"
            " and c.tier != 'service'"
            " and exists (select 1 from messages m where m.contact_id = c.id)"
        )
        params: list[object] = []
        if body.only_pending:
            sql += (
                " and not exists (select 1 from facts f where f.contact_id = c.id"
                " and f.status in ('active', 'pending'))"
            )
        if body.sort == "important":
            sql += (
                " order by c.is_starred desc,"
                " case when c.tags_json like '%家人%' then 0 else 1 end,"
                " coalesce(c.last_contact_at, '') desc"
                " limit ?"
            )
        else:
            sql += (
                " order by (select count(*) from messages m where m.contact_id = c.id) asc"
                " limit ?"
            )
        params.append(max(1, min(body.limit, 100)))
        ids = [row["id"] for row in conn.execute(sql, params)]

    started, skipped, empty = 0, 0, 0
    for contact_id in ids:
        row = conn.execute(
            "select (select count(*) from messages m where m.contact_id = c.id) as n"
            " from contacts c where c.id = ?",
            (contact_id,),
        ).fetchone()
        if row is None:
            skipped += 1
            continue
        if not row["n"]:
            empty += 1
            continue
        task = tasks.start(
            contact_id,
            None,
            body.max_messages,
            body.provider,
            False,
            True,
            None,
        )
        if task.get("duplicate"):
            skipped += 1
        else:
            started += 1
    return {
        "started": started,
        "skipped": skipped,
        "empty": empty,
        "total": len(ids),
        **tasks.queue_snapshot(),
    }


@router.post("/extract/tasks/{task_id}/cancel")
def task_cancel(task_id: str):
    if not tasks.cancel(task_id):
        raise HTTPException(status_code=404, detail="任务不存在或已结束")
    return {"ok": True}


@router.post("/extract/tasks/{task_id}/retry")
def task_retry(task_id: str):
    task = tasks.retry(task_id)
    if task is None:
        raise HTTPException(status_code=400, detail="只有失败、取消或中断的任务可以重试")
    return task


@router.delete("/extract/tasks/finished")
def task_clear_finished():
    return {"deleted": tasks.clear_finished()}


class PauseBody(BaseModel):
    paused: bool = True


@router.post("/extract/queue/pause")
def queue_pause(body: PauseBody):
    return tasks.set_paused(body.paused)


@router.get("/extract/pending-count")
def pending_count(conn: sqlite3.Connection = Depends(get_conn)):
    row = conn.execute(
        "select count(*) from contacts c where c.archived = 0 and c.is_demo = 0"
        " and c.tier != 'service'"
        " and exists (select 1 from messages m where m.contact_id = c.id)"
        " and not exists (select 1 from facts f where f.contact_id = c.id"
        " and f.status in ('active', 'pending'))"
    ).fetchone()
    queued = conn.execute(
        "select count(distinct contact_id) from extract_tasks"
        " where status in ('queued', 'running')"
    ).fetchone()
    return {"pending": int(row[0]), "queued": int(queued[0])}


@router.get("/contacts/{contact_id}/facts")
def list_facts(
    contact_id: int, status: str | None = None, conn: sqlite3.Connection = Depends(get_conn)
):
    from app.extract.fields import FIELDS

    items = rf.list_facts(conn, contact_id, status=status)
    for item in items:
        item["legacy"] = item["field"] not in FIELDS
    return {"items": items}


class BulkBody(BaseModel):
    ids: list[int]
    action: str  # accept | reject


class FactPatch(BaseModel):
    value: str | None = None
    status: str | None = None


@router.post("/facts/bulk")
def bulk_decide(body: BulkBody, conn: sqlite3.Connection = Depends(get_conn)):
    if body.action not in ("accept", "reject"):
        raise HTTPException(status_code=400, detail="action 只能是 accept 或 reject")
    status = "active" if body.action == "accept" else "rejected"
    return {"updated": rf.set_status_many(conn, body.ids, status)}


@router.patch("/facts/{fact_id}")
def patch_fact(fact_id: int, body: FactPatch, conn: sqlite3.Connection = Depends(get_conn)):
    if body.status is not None and body.status not in ("active", "pending", "rejected", "deleted"):
        raise HTTPException(status_code=400, detail="状态不合法")
    if body.value is not None and not body.value.strip():
        raise HTTPException(status_code=400, detail="值不能为空")
    if not rf.update_fact(conn, fact_id, value=body.value, status=body.status):
        raise HTTPException(status_code=404, detail=f"事实不存在：{fact_id}")
    return {"ok": True}


@router.delete("/facts/{fact_id}")
def delete_fact(fact_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    if not rf.update_fact(conn, fact_id, status="deleted"):
        raise HTTPException(status_code=404, detail=f"事实不存在：{fact_id}")
    return {"ok": True}


@router.get("/fields")
def list_field_defs():
    from app.extract import fields as fmeta

    return {
        "items": [
            {
                "field": name,
                "module": meta["module"],
                "volatility": meta["volatility"],
                "hint": meta["hint"],
            }
            for name, meta in fmeta.FIELD_META.items()
        ],
        "modules": fmeta.MODULE_ORDER,
    }


@router.get("/contacts/{contact_id}/pending")
def pending_groups(contact_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    return {"groups": rf.pending_groups(conn, contact_id)}


class RejectLegacyBody(BaseModel):
    contact_id: int | None = None


@router.post("/facts/reject-legacy")
def reject_legacy(body: RejectLegacyBody | None = None):
    body = body or RejectLegacyBody()
    with db.connect() as conn:
        count = rf.reject_unknown_fields(conn, body.contact_id)
    return {"rejected": count}


@router.get("/contacts/{contact_id}/coverage")
def contact_coverage(contact_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    if rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    return insight.coverage(conn, contact_id)


@router.get("/contacts/{contact_id}/suggest")
def contact_suggest(contact_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    if rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    items = insight.suggest(conn, contact_id)
    return {
        "items": items,
        "reason": "ok" if items else "no_recent_context",
    }


@router.get("/contacts/{contact_id}/brief")
def contact_brief(contact_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    """关系简报：一句话摘要 + 最近 3 件事 + 3 条注意事项。"""
    if rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=404, detail=f"联系人不存在：{contact_id}")
    return rbrief.build(conn, contact_id)


@router.get("/contacts/{contact_id}/profile")
def profile(contact_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    """按模块分组的画像：每个字段只给最新一条，附历史条数与过期条数。"""
    return rf.grouped_current(conn, contact_id)


@router.post("/facts/{fact_id}/accept")
def accept(fact_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    if not rf.set_status(conn, fact_id, "active"):
        raise HTTPException(status_code=404, detail=f"事实不存在：{fact_id}")
    return {"ok": True}


@router.post("/facts/{fact_id}/reject")
def reject(fact_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    if not rf.set_status(conn, fact_id, "rejected"):
        raise HTTPException(status_code=404, detail=f"事实不存在：{fact_id}")
    return {"ok": True}