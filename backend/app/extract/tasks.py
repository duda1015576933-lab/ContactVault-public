from __future__ import annotations

import logging
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta

from app import config, db
from app.extract import factory, pipeline
from app.extract.provider import ExtractionError
from app.repo import contacts as rc

_LOCK = threading.Lock()
_QUEUE_LOCK = threading.Lock()
_QUEUE_COND = threading.Condition(_QUEUE_LOCK)
_QUEUE: list[tuple[str, tuple]] = []
_WORKER_RUNNING = False
_PAUSED = False
_ACTIVE_TASK: str | None = None  # 正在执行的任务 id；None = 空闲

_log = logging.getLogger(__name__)

COLUMNS = (
    "id, contact_id, status, total, done, inserted, pending, dropped, messages,"
    " error, started_at, finished_at, since, batch_limit, provider, full, cancel_requested, mode"
)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _row_to_dict(row) -> dict:
    return {
        "id": row["id"],
        "contact_id": row["contact_id"],
        "status": row["status"],
        "total": row["total"],
        "done": row["done"],
        "inserted": row["inserted"],
        "pending": row["pending"],
        "dropped": row["dropped"],
        "messages": row["messages"],
        "error": row["error"] or "",
        "started_at": row["started_at"] or "",
        "finished_at": row["finished_at"] or "",
        "since": row["since"],
        "full": bool(row["full"]),
        "provider": row["provider"],
        "mode": row["mode"] or "full",
    }


def _update(conn, task_id: str, **fields) -> None:
    sets = ", ".join(f"{key} = ?" for key in fields)
    conn.execute(
        f"update extract_tasks set {sets} where id = ?",
        [*fields.values(), task_id],
    )
    conn.commit()


def mark_interrupted() -> int:
    """服务重启时把没跑完的任务标为 interrupted，前端可续抽。"""
    with db.connect() as conn:
        cur = conn.execute(
            "update extract_tasks set status = 'interrupted', finished_at = ?"
            " where status in ('queued', 'running')",
            (_now(),),
        )
        conn.commit()
        return cur.rowcount


def _cancel_requested(conn, task_id: str) -> bool:
    row = conn.execute(
        "select cancel_requested from extract_tasks where id = ?", (task_id,)
    ).fetchone()
    return bool(row and row["cancel_requested"])


def _db_ready() -> bool:
    """库文件与 extract_tasks 表都在才算可用。

    后台线程是进程级常驻的；当数据目录被换掉/删掉（测试 teardown、用户手动清理），
    继续跑只会把上一个库的 task_id 写到新库上。此时唯一正确的动作是退出线程。
    """
    if not config.db_path().exists():
        return False
    try:
        with db.connect() as conn:
            row = conn.execute(
                "select 1 from sqlite_master where type='table' and name='extract_tasks'"
            ).fetchone()
        return row is not None
    except sqlite3.Error:
        return False


def _safe_mark_error(task_id: str, reason: str = "任务异常退出") -> None:
    """兜底写 error；库本身不可用时只记日志，绝不让异常逃出线程。"""
    try:
        with db.connect() as conn:
            _update(conn, task_id, status="error", error=reason, finished_at=_now())
    except sqlite3.Error as exc:
        _log.warning("extract worker: 任务 %s 收尾失败（数据库不可用）：%s", task_id, exc)


def wait_idle(timeout: float = 10.0) -> bool:
    """等队列清空且没有任务在执行（测试收尾与优雅停机共用）。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with _QUEUE_COND:
            idle = _ACTIVE_TASK is None and not _QUEUE
        if idle:
            return True
        time.sleep(0.02)
    return False


def _execute(
    task_id: str,
    contact_id: int,
    since: str | None,
    limit: int | None,
    choice: str | None,
    full: bool,
    allow_fallback: bool,
    since_id: int | None,
    mode: str = "full",
) -> None:
    with db.connect() as conn:
        _update(conn, task_id, status="running", started_at=_now())
        try:
            if (
                since
                and not allow_fallback
                and pipeline.count_rows(conn, contact_id, since, since_id) == 0
            ):
                _update(
                    conn,
                    task_id,
                    status="cancelled" if _cancel_requested(conn, task_id) else "done",
                    finished_at=_now(),
                )
                return
            provider = factory.build_choice(conn, choice)
            total_chunks = max(
                1,
                pipeline.estimate(
                    conn,
                    contact_id,
                    since,
                    limit,
                    full=full,
                    provider_kind="ollama" if choice == "ollama" else "cloud",
                    allow_fallback=allow_fallback,
                    since_id=since_id,
                )["chunks"],
            )
            _update(conn, task_id, total=total_chunks)

            def progress(done: int, _total: int, processed: int) -> bool:
                _update(conn, task_id, done=done, messages=processed)
                row = conn.execute(
                    "select cancel_requested from extract_tasks where id = ?", (task_id,)
                ).fetchone()
                return not bool(row and row["cancel_requested"])

            result = pipeline.run(
                conn,
                contact_id,
                provider,
                since=since,
                limit=limit,
                full=full,
                progress=progress,
                allow_fallback=allow_fallback,
                since_id=since_id,
                mode=mode,
            )
            if result.watermark:
                rc.set_extracted_until(
                    conn, contact_id, result.watermark, result.watermark_id
                )
            # 取消可能发生在「最后一个切片执行中」：pipeline 只在切片开始前检查，
            # 单切片任务因此永远看不到取消。落库前用事实状态覆盖，避免误报 done。
            cancelled = result.cancelled or _cancel_requested(conn, task_id)
            status = "cancelled" if cancelled else "done"
            _update(
                conn,
                task_id,
                status=status,
                done=result.chunks,
                total=max(result.chunks, total_chunks),
                inserted=result.inserted,
                pending=result.pending,
                dropped=result.dropped,
                messages=result.messages,
                finished_at=_now(),
            )
        except ExtractionError as exc:
            _update(conn, task_id, status="error", error=str(exc), finished_at=_now())
        except Exception as exc:  # noqa: BLE001
            _update(
                conn,
                task_id,
                status="error",
                error=f"抽取失败：{exc}",
                finished_at=_now(),
            )


def _worker() -> None:
    """串行消费队列：本地/云端都一次只跑一个，避免并发打爆模型与磁盘。"""
    global _WORKER_RUNNING, _ACTIVE_TASK
    while True:
        with _QUEUE_COND:
            while not _QUEUE or _PAUSED:
                _QUEUE_COND.wait()
            task_id, args = _QUEUE.pop(0)
            _ACTIVE_TASK = task_id
        if not _db_ready():
            # 库/表已不存在（数据目录被换掉）：安静退出并释放 worker 标志，
            # 让下一次 _enqueue 重新起线程，而不是把旧 task_id 写到新库上。
            _log.warning(
                "extract worker: 数据库不可用，队列含 %d 项，线程退出", len(_QUEUE) + 1
            )
            with _QUEUE_COND:
                _QUEUE.clear()
                _ACTIVE_TASK = None
                _WORKER_RUNNING = False
            return
        try:
            with db.connect() as conn:
                row = conn.execute(
                    "select cancel_requested from extract_tasks where id = ?", (task_id,)
                ).fetchone()
            if row and row["cancel_requested"]:
                with db.connect() as conn:
                    _update(conn, task_id, status="cancelled", finished_at=_now())
                continue
            _execute(task_id, *args)
        except Exception:  # noqa: BLE001 - 单个任务失败不能拖垮整个队列
            _safe_mark_error(task_id)
        finally:
            with _QUEUE_COND:
                _ACTIVE_TASK = None


def _enqueue(task_id: str, args: tuple) -> None:
    global _WORKER_RUNNING
    with _QUEUE_COND:
        _QUEUE.append((task_id, args))
        if not _WORKER_RUNNING:
            _WORKER_RUNNING = True
            threading.Thread(target=_worker, daemon=True).start()
        _QUEUE_COND.notify()


def queue_snapshot() -> dict:
    with _QUEUE_LOCK:
        return {
            "queued": len(_QUEUE),
            "worker": _WORKER_RUNNING,
            "paused": _PAUSED,
            "active": _ACTIVE_TASK,
        }


def set_paused(paused: bool) -> dict:
    global _PAUSED
    with _QUEUE_COND:
        _PAUSED = bool(paused)
        if not _PAUSED:
            _QUEUE_COND.notify_all()
    return queue_snapshot()


def retry(task_id: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            f"select {COLUMNS} from extract_tasks where id = ?", (task_id,)
        ).fetchone()
        if row is None or row["status"] not in ("error", "cancelled", "interrupted"):
            return None
        return start(
            row["contact_id"],
            row["since"],
            row["batch_limit"],
            row["provider"],
            bool(row["full"]),
            True,
            None,
            row["mode"] or "full",
        )


def clear_finished() -> int:
    with db.connect() as conn:
        cur = conn.execute(
            "delete from extract_tasks where status not in ('queued', 'running')"
        )
        conn.commit()
        return cur.rowcount


def start(
    contact_id: int,
    since: str | None,
    limit: int | None,
    choice: str | None = None,
    full: bool = False,
    allow_fallback: bool = True,
    since_id: int | None = None,
    mode: str = "full",
) -> dict:
    task_id = uuid.uuid4().hex[:12]
    with _LOCK, db.connect() as conn:
        running = conn.execute(
            f"select {COLUMNS} from extract_tasks"
            " where contact_id = ? and status in ('queued', 'running')"
            " order by rowid desc limit 1",
            (contact_id,),
        ).fetchone()
        if running is not None:
            return {**_row_to_dict(running), "duplicate": True}
        conn.execute(
            f"insert into extract_tasks({COLUMNS}) values"
            " (?, ?, 'queued', 0, 0, 0, 0, 0, 0, '', '', '', ?, ?, ?, ?, 0, ?)",
            (task_id, contact_id, since, limit, choice, 1 if full else 0, mode),
        )
        conn.commit()
        row = conn.execute(
            f"select {COLUMNS} from extract_tasks where id = ?", (task_id,)
        ).fetchone()
        snapshot = {**_row_to_dict(row), "duplicate": False}
    _enqueue(
        task_id,
        (
            contact_id,
            since,
            limit,
            choice,
            full,
            allow_fallback,
            since_id,
            mode,
        ),
    )
    return snapshot


def get(task_id: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            f"select {COLUMNS} from extract_tasks where id = ?", (task_id,)
        ).fetchone()
        return _row_to_dict(row) if row else None


def cancel(task_id: str) -> bool:
    with db.connect() as conn:
        cur = conn.execute(
            "update extract_tasks set cancel_requested = 1"
            " where id = ? and status in ('queued', 'running')",
            (task_id,),
        )
        conn.commit()
        return cur.rowcount > 0


def recent(limit: int = 20) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            f"select {COLUMNS} from extract_tasks order by rowid desc limit ?", (limit,)
        ).fetchall()
        names = {
            row["id"]: row["primary_name"]
            for row in conn.execute("select id, primary_name from contacts")
        }
        return [
            {**_row_to_dict(row), "contact_name": names.get(row["contact_id"], "")}
            for row in rows
        ]


def purge_old(keep: int = 50, days: int = 30) -> int:
    """任务表清理：只留最近 keep 条与 30 天内完成的记录。"""
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with db.connect() as conn:
        cur = conn.execute(
            "delete from extract_tasks where coalesce(finished_at, started_at, '') < ?"
            " and id not in (select id from extract_tasks order by rowid desc limit ?)",
            (cutoff, keep),
        )
        conn.commit()
        return cur.rowcount
