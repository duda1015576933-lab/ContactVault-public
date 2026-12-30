import json
import time
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import config, db
from app.api import extract as extract_api
from app.main import app
from app.repo import contacts as rc
from app.repo import messages as rm
from app.repo import sources as rs


class FakeProvider:
    name = "fake"

    def __init__(self):
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        quote = "我在学吉他"
        return json.dumps(
            [{"field": "活动偏好", "value": "吉他", "quote": quote, "confidence": 0.9}],
            ensure_ascii=False,
        )


def _seed_many(cid: int, count: int) -> None:
    now = datetime.now()
    with db.connect() as conn:
        sid = rs.create_source(conn, "chat", "t.csv")
        rm.insert_messages(
            conn,
            cid,
            sid,
            [
                ((now - timedelta(minutes=count - i)).isoformat(timespec="seconds"), "them", "我在学吉他")
                for i in range(count)
            ],
        )


def _client_and_contact(count: int = 20) -> tuple[TestClient, int]:
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "任务对象")
    _seed_many(cid, count)
    return TestClient(app), cid


def test_estimate_reports_scope(tmp_data):
    client, cid = _client_and_contact(30)
    body = client.get(f"/api/extract/contacts/{cid}/estimate").json()
    assert body["messages"] == 30
    assert body["chunks"] >= 1
    assert body["est_seconds"] >= 3
    assert body["watermark"] is None


def test_task_runs_to_done_and_sets_watermark(tmp_data):
    client, cid = _client_and_contact(30)
    extract_api.set_provider(FakeProvider())
    try:
        started = client.post(f"/api/extract/tasks/contacts/{cid}").json()
        assert started["status"] in ("queued", "running")
        deadline = time.time() + 10
        snapshot = started
        while time.time() < deadline:
            snapshot = client.get(f"/api/extract/tasks/{started['id']}").json()
            if snapshot["status"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.1)
        assert snapshot["status"] == "done", snapshot
        assert snapshot["inserted"] >= 1
        assert snapshot["messages"] == 30
    finally:
        extract_api.set_provider(None)

    with db.connect() as conn:
        assert rc.get_extracted_until(conn, cid) is not None


def test_incremental_window_uses_watermark(tmp_data):
    client, cid = _client_and_contact(5)
    with db.connect() as conn:
        rc.set_extracted_until(conn, cid, datetime.now().isoformat(timespec="seconds"))
    body = client.get(f"/api/extract/contacts/{cid}/estimate").json()
    assert body["watermark"] is not None
    assert body["since"] == body["watermark"]


def test_cancel_sets_flag(tmp_data):
    client, cid = _client_and_contact(5)
    extract_api.set_provider(FakeProvider())
    try:
        started = client.post(f"/api/extract/tasks/contacts/{cid}").json()
        resp = client.post(f"/api/extract/tasks/{started['id']}/cancel")
        # 任务可能已经跑完，此时 404「任务不存在或已结束」也算合理
        assert resp.status_code in (200, 404)
        if resp.status_code == 200:
            assert resp.json()["ok"] is True
    finally:
        extract_api.set_provider(None)

def test_batch_important_prefers_starred(tmp_data, monkeypatch):
    db.init_db()
    with db.connect() as conn:
        plain = rc.create_contact(conn, "普通同事")
        starred = rc.create_contact(conn, "重要朋友")
        rc.set_flags(conn, starred, is_starred=1)
    _seed_many(plain, 10)
    _seed_many(starred, 10)
    picked: list[int] = []

    def fake_start(contact_id, *args, **kwargs):
        picked.append(contact_id)
        return {"duplicate": False}

    monkeypatch.setattr(extract_api.tasks, "start", fake_start)
    body = TestClient(app).post(
        "/api/extract/batch",
        json={"sort": "important", "limit": 1, "only_pending": True},
    ).json()
    assert body["started"] == 1
    assert picked == [starred]


def test_cancel_requested_at_end_marks_cancelled(tmp_data, monkeypatch):
    from types import SimpleNamespace

    from app.extract import tasks as tasks_module

    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "cancel-at-end")
        conn.execute(
            "insert into extract_tasks(id, contact_id, status, provider)"
            " values (?, ?, 'queued', 'ollama')",
            ("cancel-at-end", cid),
        )
        conn.commit()

    class _Provider:
        name = "fake"

        def complete(self, system: str, user: str) -> str:
            return "[]"

    monkeypatch.setattr(
        tasks_module.factory, "build_choice", lambda conn, choice: _Provider()
    )
    monkeypatch.setattr(tasks_module.pipeline, "estimate", lambda *a, **k: {"chunks": 1})

    def fake_run(conn, *args, **kwargs):
        with db.connect() as other:
            other.execute(
                "update extract_tasks set cancel_requested = 1 where id = ?",
                ("cancel-at-end",),
            )
            other.commit()
        return SimpleNamespace(
            watermark="2026-01-01T00:00:00",
            watermark_id=1,
            chunks=1,
            inserted=0,
            pending=0,
            dropped=0,
            messages=2,
            cancelled=False,
        )

    monkeypatch.setattr(tasks_module.pipeline, "run", fake_run)
    tasks_module._execute("cancel-at-end", cid, None, None, "ollama", False, True, None)

    with db.connect() as conn:
        row = conn.execute(
            "select status, messages from extract_tasks where id = ?", ("cancel-at-end",)
        ).fetchone()
    assert row["status"] == "cancelled"
    assert row["messages"] == 2


def test_worker_exits_when_db_missing(tmp_path, monkeypatch):
    """库/表不存在时 worker 必须安静退出、复位标志并清空队列（R3）。"""
    from app.extract import tasks as tasks_module

    empty = tmp_path / "empty-data"
    empty.mkdir()
    monkeypatch.setattr(config, "data_dir", lambda: empty)
    assert not (empty / "contactvault.db").exists()

    tasks_module._enqueue("stray-task", (1, None, None, None, False, True, None))

    deadline = time.time() + 2
    snapshot = tasks_module.queue_snapshot()
    while time.time() < deadline and snapshot["worker"]:
        time.sleep(0.02)
        snapshot = tasks_module.queue_snapshot()

    assert snapshot["worker"] is False, snapshot
    assert tasks_module._QUEUE == []
    assert tasks_module._ACTIVE_TASK is None
    # 库不应被 worker 建出来（连空库都不该产生）
    assert not (empty / "contactvault.db").exists()


def test_safe_mark_error_swallows_when_db_gone(tmp_path, monkeypatch, caplog):
    """兜底写 error 时数据库不可用，只能记日志，绝不能再抛出（R3）。"""
    from app.extract import tasks as tasks_module

    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.setattr(config, "data_dir", lambda: gone)
    caplog.set_level("WARNING", logger="app.extract.tasks")

    tasks_module._safe_mark_error("ghost-task", "任务异常退出")  # 不得抛异常

    assert any("收尾失败" in record.getMessage() for record in caplog.records)


def test_enqueue_restarts_worker_after_exit(tmp_path, monkeypatch):
    """worker 因库不可用退出后，再 _enqueue 必须能重新起线程并消费。"""
    from app.extract import tasks as tasks_module

    empty = tmp_path / "empty-data"
    empty.mkdir()
    monkeypatch.setattr(config, "data_dir", lambda: empty)

    tasks_module._enqueue("first", (1, None, None, None, False, True, None))
    assert tasks_module.wait_idle(2.0)
    assert tasks_module.queue_snapshot()["worker"] is False

    monkeypatch.setattr(config, "data_dir", lambda: tmp_path)
    db.init_db()
    monkeypatch.setattr(tasks_module, "_execute", lambda *a, **k: None)
    tasks_module._enqueue("second", (1, None, None, None, False, True, None))
    assert tasks_module.queue_snapshot()["worker"] is True
    assert tasks_module.wait_idle(2.0)


def test_batch_persists_facts_only_mode(tmp_data, monkeypatch):
    from app.extract import tasks as tasks_module

    db.init_db()
    _, cid = _client_and_contact(10)
    monkeypatch.setattr(tasks_module, "_enqueue", lambda *a, **k: None)
    resp = TestClient(app).post(
        "/api/extract/batch",
        json={"ids": [cid], "mode": "facts_only"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["started"] == 1
    with db.connect() as conn:
        row = conn.execute(
            "select mode from extract_tasks where contact_id = ?", (cid,)
        ).fetchone()
    assert row["mode"] == "facts_only"
