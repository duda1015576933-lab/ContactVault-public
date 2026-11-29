"""facts 表并发写入：两个线程同时插入不得抛 `database is locked`，且行数正确。

背景：SQLite 默认 rollback journal 模式下，两个连接同时写会直接抛
`sqlite3.OperationalError: database is locked`，表现为「抽取过程中界面偶发报错、
已抽取事实丢失」。db.connect() 已切到 WAL 并依赖 busy timeout 排队，
这里用真实双连接复现并发场景，锁死这一行为。
"""

import threading
from datetime import datetime

from app import db
from app.repo import contacts as rc
from app.repo import facts as rf

PER_THREAD = 25


def _new_conn():
    """每线程独立连接：跨线程共享 sqlite 连接会让 WAL 语义失效，测不到真并发。"""
    return db.connect()


def test_two_threads_insert_facts_without_database_locked(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "并发对象")

    observed_at = datetime.now().isoformat(timespec="seconds")
    errors: list[BaseException] = []
    inserted_ids: list[int] = []
    ids_lock = threading.Lock()
    barrier = threading.Barrier(2)

    def worker(prefix: str) -> None:
        conn = _new_conn()
        try:
            # 两个线程在连接就绪后同时起跑，最大化锁竞争窗口
            barrier.wait(timeout=10)
            for index in range(PER_THREAD):
                fact_id = rf.insert_fact(
                    conn,
                    cid,
                    "活动偏好",
                    f"{prefix}-{index}",
                    0.9,
                    quote="我最近在学吉他",
                    observed_at=observed_at,
                    status="active",
                )
                if fact_id is not None:
                    with ids_lock:
                        inserted_ids.append(fact_id)
        except BaseException as exc:  # noqa: BLE001 - 需要记录任何线程内异常
            errors.append(exc)
        finally:
            conn.close()

    threads = [
        threading.Thread(target=worker, args=("A",), name="writer-A"),
        threading.Thread(target=worker, args=("B",), name="writer-B"),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    # 1) 没有任何线程存活（超时即视为卡死在锁等待上）
    assert [thread.is_alive() for thread in threads] == [False, False]
    # 2) 两个线程都没有异常，尤其是 database is locked
    assert errors == []
    assert not any("locked" in str(exc).lower() for exc in errors)
    # 3) 每次插入都拿到了 rowid，没有静默失败
    assert len(inserted_ids) == PER_THREAD * 2

    with db.connect() as conn:
        total = conn.execute("select count(*) from facts").fetchone()[0]
        prefixes = {
            row["value"].split("-")[0]
            for row in conn.execute("select value from facts")
        }
    # 4) 总行数 == 预期，且两个线程的数据都在（不存在互相覆盖/丢失）
    assert total == PER_THREAD * 2
    assert prefixes == {"A", "B"}


def test_concurrent_inserts_keep_every_value(tmp_data):
    """并发结束后逐条核对：任何一个线程的写入被锁吞掉都会在这里变红。"""
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "并发对象")
    observed_at = datetime.now().isoformat(timespec="seconds")
    barrier = threading.Barrier(2)

    def worker(prefix: str) -> None:
        conn = _new_conn()
        try:
            barrier.wait(timeout=10)
            for index in range(PER_THREAD):
                rf.insert_fact(
                    conn,
                    cid,
                    "近期计划",
                    f"{prefix}-{index}",
                    0.9,
                    quote="下周去重庆",
                    observed_at=observed_at,
                    status="active",
                )
        finally:
            conn.close()

    threads = [
        threading.Thread(target=worker, args=("A",)),
        threading.Thread(target=worker, args=("B",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    with db.connect() as conn:
        values = {row["value"] for row in rf.list_facts(conn, cid)}

    expected = {f"{prefix}-{index}" for prefix in ("A", "B") for index in range(PER_THREAD)}
    assert values == expected