"""链路 3：抽取任务状态机 + 后台 worker 与请求线程并发写 SQLite。

状态机：queued → running → done / error / cancelled / interrupted（可续跑）。
并发：worker（独立连接、独立线程）与请求线程/读线程同时读写同一 WAL 库，
      验证不出现「database is locked」，并观察 busy_timeout 的默认值。
"""

from __future__ import annotations

import sqlite3
import threading
import time

import pytest

from _it_helpers import filler_rows, wait_status, wait_task, wait_until

from app import db
from app.api import extract as extract_api
from app.extract import tasks as tasks_module
from app.extract.provider import ExtractionError

FACTS = [
    {"field": "正在忙的事", "value": "准备科目三", "quote": "准备科目三", "confidence": 0.9},
]


@pytest.fixture
def good_provider(fake_provider):
    provider = fake_provider(items=FACTS)
    extract_api.set_provider(provider)
    return provider


def test_task_lifecycle_queued_running_done(client, seed, fake_provider):
    contact_id = seed()
    gate = threading.Event()
    provider = fake_provider(items=FACTS, gate=gate)
    extract_api.set_provider(provider)

    # 先暂停队列：worker 在调用 provider.complete() 之前就会把行改成 running，
    # 不暂停的话 queued 只是瞬时态，无法确定性观测（历史 flaky 的根因）。
    paused = client.post("/api/extract/queue/pause", json={"paused": True})
    assert paused.status_code == 200, paused.text
    assert paused.json()["paused"] is True

    started = client.post(
        f"/api/extract/tasks/contacts/{contact_id}", json={"max_messages": 50}
    )
    assert started.status_code == 200, started.text
    task = started.json()
    # 队列暂停期间 queued 是稳定状态，且任务行已经落库
    assert task["status"] == "queued"
    assert task["duplicate"] is False
    with db.connect() as conn:
        row = conn.execute(
            "select status, started_at, finished_at from extract_tasks where id = ?",
            (task["id"],),
        ).fetchone()
    assert row["status"] == "queued"
    assert row["started_at"] == ""
    assert row["finished_at"] == ""
    assert provider.calls == []  # 暂停期间 worker 不消费队列

    # 恢复队列后，worker 才把任务推进到 running
    resumed = client.post("/api/extract/queue/pause", json={"paused": False})
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["paused"] is False

    running = wait_status(client, task["id"], "running")
    assert running["started_at"] != ""
    assert running["finished_at"] == ""
    with db.connect() as conn:
        assert conn.execute(
            "select status from extract_tasks where id = ?", (task["id"],)
        ).fetchone()["status"] == "running"

    gate.set()
    done = wait_task(client, task["id"])
    assert done["status"] == "done", done
    assert done["messages"] == 2
    assert done["inserted"] == 1
    assert done["finished_at"] != ""
    assert done["total"] >= done["done"] >= 1

    with db.connect() as conn:
        assert conn.execute(
            "select count(*) from facts where contact_id = ? and status = 'active'",
            (contact_id,),
        ).fetchone()[0] == 1
        assert conn.execute(
            "select count(*) from extract_tasks where status in ('queued', 'running')"
        ).fetchone()[0] == 0
        # 水位推进：两片消息全部处理完，水位必须精确等于最后一条消息的时间戳
        # （而不是「非空」这种弱断言，写错水位会直接导致续抽漏消息）。
        watermark = conn.execute(
            "select extracted_until from contacts where id = ?", (contact_id,)
        ).fetchone()[0]
        last_ts = conn.execute(
            "select max(ts) from messages where contact_id = ?", (contact_id,)
        ).fetchone()[0]
    assert watermark == last_ts


def test_duplicate_start_returns_same_running_task(client, seed, fake_provider):
    contact_id = seed()
    gate = threading.Event()
    extract_api.set_provider(fake_provider(items=FACTS, gate=gate))

    first = client.post(f"/api/extract/tasks/contacts/{contact_id}", json={}).json()
    wait_status(client, first["id"], "running")
    wait_until(
        lambda: client.get(f"/api/extract/tasks/{first['id']}").json()["status"] == "running",
        message="任务未进入 running",
    )
    second = client.post(f"/api/extract/tasks/contacts/{contact_id}", json={}).json()
    assert second["duplicate"] is True
    assert second["id"] == first["id"]
    with db.connect() as conn:
        assert conn.execute(
            "select count(*) from extract_tasks where contact_id = ?", (contact_id,)
        ).fetchone()[0] == 1

    gate.set()
    assert wait_task(client, first["id"])["status"] == "done"


def test_cancel_queued_task_skips_execution(client, seed, fake_provider):
    contact_id = seed()
    provider = fake_provider(items=FACTS)
    extract_api.set_provider(provider)

    assert client.post("/api/extract/queue/pause", json={"paused": True}).json()["paused"] is True
    queued = client.post(f"/api/extract/tasks/contacts/{contact_id}", json={}).json()
    assert queued["status"] == "queued"

    assert client.post(f"/api/extract/tasks/{queued['id']}/cancel").status_code == 200
    with db.connect() as conn:
        assert conn.execute(
            "select cancel_requested from extract_tasks where id = ?", (queued["id"],)
        ).fetchone()[0] == 1

    client.post("/api/extract/queue/pause", json={"paused": False})
    finished = wait_task(client, queued["id"])
    assert finished["status"] == "cancelled"
    assert finished["messages"] == 0
    assert provider.calls == []  # 排队期取消：模型一次都没被调用
    with db.connect() as conn:
        assert conn.execute("select count(*) from facts").fetchone()[0] == 0
        assert conn.execute(
            "select extracted_until from contacts where id = ?", (contact_id,)
        ).fetchone()[0] is None


def test_cancel_running_task_stops_after_current_chunk(client, seed, fake_provider):
    rows = filler_rows(200)
    contact_id = seed("取消中的联系人", rows=rows)
    gate = threading.Event()
    provider = fake_provider(
        items=[
            {
                "field": "正在忙的事",
                "value": "测试中",
                "quote": rows[0][2],
                "confidence": 0.9,
            }
        ],
        gate=gate,
    )
    extract_api.set_provider(provider)

    started = client.post(
        f"/api/extract/tasks/contacts/{contact_id}", json={"max_messages": 200}
    ).json()
    wait_status(client, started["id"], "running")
    # 等第一片真正进入模型调用，确保取消请求发生在「处理中」而不是「排队中」
    wait_until(lambda: len(provider.calls) == 1, message="第一片未开始调用模型")

    assert client.post(f"/api/extract/tasks/{started['id']}/cancel").status_code == 200
    gate.set()
    finished = wait_task(client, started["id"])

    assert finished["status"] == "cancelled"
    # 切片按「字符数 6000 / 消息数 150」双重上限切分，第一片处理完即停
    processed = finished["messages"]
    assert 0 < processed < 200
    assert len(provider.calls) == 1  # 第二片没有并发模型调用

    with db.connect() as conn:
        watermark = conn.execute(
            "select extracted_until from contacts where id = ?", (contact_id,)
        ).fetchone()[0]
    # 水位只推进到已完整处理的那一片的最后一条，续跑不会漏消息
    assert watermark == rows[processed - 1][0]


def test_failure_then_retry_then_retry_rejected(client, seed, fake_provider):
    contact_id = seed()
    extract_api.set_provider(fake_provider(error=ExtractionError("模型服务不可用")))

    started = client.post(f"/api/extract/tasks/contacts/{contact_id}", json={}).json()
    failed = wait_task(client, started["id"])
    assert failed["status"] == "error"
    assert failed["error"] == "模型服务不可用"
    with db.connect() as conn:
        row = conn.execute(
            "select status, error, finished_at from extract_tasks where id = ?",
            (started["id"],),
        ).fetchone()
    assert row["status"] == "error"
    assert row["error"] == "模型服务不可用"
    assert row["finished_at"]

    extract_api.set_provider(fake_provider(items=FACTS))
    retried = client.post(f"/api/extract/tasks/{started['id']}/retry")
    assert retried.status_code == 200, retried.text
    assert retried.json()["id"] != started["id"]
    assert retried.json()["contact_id"] == contact_id
    finished = wait_task(client, retried.json()["id"])
    assert finished["status"] == "done"
    assert finished["inserted"] == 1

    # done 的任务不能再重试
    again = client.post(f"/api/extract/tasks/{finished['id']}/retry")
    assert again.status_code == 400
    assert again.json()["detail"] == "只有失败、取消或中断的任务可以重试"

    # 不存在的任务
    assert client.get("/api/extract/tasks/not-a-task").status_code == 404
    assert client.post("/api/extract/tasks/not-a-task/cancel").status_code == 404


def test_interrupted_task_can_be_resumed(client, seed, good_provider):
    contact_id = seed()
    task_id = "interrupted-task"
    with db.connect() as conn:
        conn.execute(
            "insert into extract_tasks(id, contact_id, status, since, batch_limit, provider)"
            " values (?, ?, 'running', null, 50, 'ollama')",
            (task_id, contact_id),
        )
        conn.commit()

    # 服务重启时的收尾逻辑：把在跑的标成 interrupted
    assert tasks_module.mark_interrupted() == 1
    with db.connect() as conn:
        assert conn.execute(
            "select status from extract_tasks where id = ?", (task_id,)
        ).fetchone()["status"] == "interrupted"

    resumed = client.post(f"/api/extract/tasks/{task_id}/retry")
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["contact_id"] == contact_id
    assert resumed.json()["id"] != task_id
    assert wait_task(client, resumed.json()["id"])["status"] == "done"


def test_queue_pause_keeps_task_queued_then_resume(client, seed, good_provider):
    contact_id = seed()
    assert client.post("/api/extract/queue/pause", json={"paused": True}).json() == {
        "queued": 0,
        "worker": True,
        "paused": True,
        "active": None,
    }
    started = client.post(f"/api/extract/tasks/contacts/{contact_id}", json={}).json()
    time.sleep(0.3)
    assert client.get(f"/api/extract/tasks/{started['id']}").json()["status"] == "queued"
    assert good_provider.calls == []

    snapshot = client.post("/api/extract/queue/pause", json={"paused": False}).json()
    assert snapshot["paused"] is False
    assert snapshot["queued"] >= 1
    assert wait_task(client, started["id"])["status"] == "done"


def test_two_contacts_serialized_without_database_locked(client, seed, fake_provider):
    first_id = seed("并发甲", rows=filler_rows(60))
    second_id = seed("并发乙", rows=filler_rows(40))
    provider = fake_provider(items=FACTS, delay=0.05)
    extract_api.set_provider(provider)

    first = client.post(f"/api/extract/tasks/contacts/{first_id}", json={"max_messages": 100}).json()
    second = client.post(f"/api/extract/tasks/contacts/{second_id}", json={"max_messages": 100}).json()
    assert first["id"] != second["id"]

    errors: list[str] = []
    stop = threading.Event()

    def reader() -> None:
        """模拟「另一个进程/请求在并发读写」：每轮读统计并写一次设置项。"""
        tick = 0
        while not stop.is_set():
            tick += 1
            try:
                with db.connect() as conn:
                    conn.execute("select count(*) from messages").fetchone()
                    conn.execute(
                        "insert into settings(key, value_json) values (?, ?)"
                        " on conflict(key) do update set value_json = excluded.value_json",
                        ("it_probe", str(tick)),
                    )
                    conn.commit()
            except sqlite3.Error as exc:  # 这里若出现 database is locked 就是真实缺陷
                errors.append(f"{type(exc).__name__}: {exc}")
            time.sleep(0.005)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        done_first = wait_task(client, first["id"])
        done_second = wait_task(client, second["id"])
    finally:
        stop.set()
        thread.join(5)

    assert errors == [], errors[:3]
    assert done_first["status"] == "done" and done_second["status"] == "done"
    assert first["id"] in {t["id"] for t in client.get("/api/extract/tasks").json()["items"]}

    with db.connect() as conn:
        assert conn.execute("pragma busy_timeout").fetchone()[0] >= 1000
        assert conn.execute("pragma journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute(
            "select count(*) from extract_tasks where status in ('queued', 'running')"
        ).fetchone()[0] == 0
        assert conn.execute(
            "select count(*) from contacts where extracted_until is not null"
        ).fetchone()[0] == 2


def test_recent_list_and_clear_finished(client, seed, good_provider):
    contact_id = seed()
    first = client.post(f"/api/extract/tasks/contacts/{contact_id}", json={}).json()
    assert wait_task(client, first["id"])["status"] == "done"

    listing = client.get("/api/extract/tasks?limit=5").json()
    assert listing["items"][0]["id"] == first["id"]
    assert listing["items"][0]["contact_name"] == "集成测试-张三"
    assert set(listing) >= {"items", "queued", "worker", "paused", "active"}

    cleared = client.delete("/api/extract/tasks/finished")
    assert cleared.status_code == 200
    assert cleared.json()["deleted"] >= 1
    with db.connect() as conn:
        assert conn.execute("select count(*) from extract_tasks").fetchone()[0] == 0


def test_batch_endpoint_queues_contacts_and_dedupes(client, seed, good_provider):
    first_id = seed("批量甲")
    second_id = seed("批量乙")

    # 先暂停队列，确保两条任务在第二次批量入队时仍处于 queued，能稳定验证去重
    assert client.post("/api/extract/queue/pause", json={"paused": True}).status_code == 200
    batch = client.post(
        "/api/extract/batch",
        json={"ids": [first_id, second_id, 999999], "only_pending": True, "max_messages": 50},
    )
    assert batch.status_code == 200, batch.text
    data = batch.json()
    assert data["started"] == 2
    assert data["skipped"] == 1  # 999999 不存在
    assert data["empty"] == 0
    assert data["total"] == 3

    # 同一个联系人再排一次：正在跑/排队时判为重复
    again = client.post(
        "/api/extract/batch", json={"ids": [first_id, second_id], "only_pending": False}
    ).json()
    assert again["skipped"] == 2 and again["started"] == 0

    resumed = client.post("/api/extract/queue/pause", json={"paused": False})
    assert resumed.status_code == 200

    with db.connect() as conn:
        assert conn.execute(
            "select count(*) from extract_tasks where status in ('queued', 'running')"
        ).fetchone()[0] >= 1

    wait_until(
        lambda: client.get("/api/extract/pending-count").json()["queued"] == 0,
        timeout=30,
        message="批量任务未跑完",
    )
    with db.connect() as conn:
        assert conn.execute(
            "select count(*) from facts where status = 'active'"
        ).fetchone()[0] == 2


def test_D06_cancel_single_chunk_task_should_end_cancelled(client, seed, fake_provider):
    """D-06 已修复，此用例为回归门禁：单切片任务取消后必须 cancelled。"""
    contact_id = seed()  # 两条消息 → 单个切片
    gate = threading.Event()
    provider = fake_provider(items=FACTS, gate=gate)
    extract_api.set_provider(provider)

    started = client.post(
        f"/api/extract/tasks/contacts/{contact_id}", json={"max_messages": 50}
    ).json()
    wait_status(client, started["id"], "running")
    wait_until(lambda: len(provider.calls) == 1, message="切片未开始调用模型")

    assert client.post(f"/api/extract/tasks/{started['id']}/cancel").status_code == 200
    with db.connect() as conn:
        assert conn.execute(
            "select cancel_requested from extract_tasks where id = ?", (started["id"],)
        ).fetchone()[0] == 1

    gate.set()
    finished = wait_task(client, started["id"])
    assert finished["status"] == "cancelled", finished
    # 取消发生在切片执行中，该片已经完整落库：水位推进到它，续抽不会漏
    assert finished["messages"] == 2
    with db.connect() as conn:
        watermark = conn.execute(
            "select extracted_until from contacts where id = ?", (contact_id,)
        ).fetchone()[0]
        last_ts = conn.execute(
            "select max(ts) from messages where contact_id = ?", (contact_id,)
        ).fetchone()[0]
    assert watermark == last_ts

def test_two_writers_insert_into_same_facts_table(seed):
    """两个独立连接同时写 facts：WAL + busy_timeout 下不得 locked，也不能丢行。

    与「worker + 读线程」的用例互补：这里模拟两个写入者（两个请求线程/两个后台任务）
    同时向同一张 facts 表插入，检验的是连接级并发策略，而不是任务状态机。
    """
    from app.repo import facts as repo_facts

    contact_id = seed("并发写入者")
    per_writer = 30
    observed_at = "2026-01-01T00:00:00"
    barrier = threading.Barrier(2)
    errors: list[str] = []
    written: list[int] = []
    dropped: list[str] = []
    guard = threading.Lock()

    def writer(prefix: str) -> None:
        conn = db.connect()
        try:
            barrier.wait(10)  # 两个写入者尽量在同一时刻开始
            for index in range(per_writer):
                value = f"{prefix}-{index}"
                fact_id = repo_facts.insert_fact(
                    conn,
                    contact_id,
                    "活动偏好",
                    value,
                    0.9,
                    "引文",
                    observed_at,
                    "active",
                )
                with guard:
                    if fact_id is None:
                        dropped.append(value)
                    else:
                        written.append(fact_id)
                time.sleep(0.002)  # 拉长写窗口，放大锁竞争
        except sqlite3.Error as exc:  # database is locked 等都属于真实缺陷
            with guard:
                errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            conn.close()

    threads = [
        threading.Thread(target=writer, args=(prefix,), daemon=True)
        for prefix in ("甲", "乙")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)

    assert all(not thread.is_alive() for thread in threads), "写入线程未在 30s 内结束"
    assert errors == [], errors[:3]
    assert dropped == [], dropped[:3]
    assert len(written) == 2 * per_writer
    assert len(set(written)) == 2 * per_writer  # 没有主键/行丢失

    with db.connect() as conn:
        total = conn.execute(
            "select count(*) from facts where contact_id = ?", (contact_id,)
        ).fetchone()[0]
        values = {
            row[0]
            for row in conn.execute(
                "select value from facts where contact_id = ?", (contact_id,)
            )
        }
        journal = conn.execute("pragma journal_mode").fetchone()[0].lower()

    assert total == 2 * per_writer
    assert values == {f"{prefix}-{index}" for prefix in ("甲", "乙") for index in range(per_writer)}
    assert journal == "wal"
