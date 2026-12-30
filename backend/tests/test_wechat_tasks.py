"""微信直读异步任务 API 与取消/清理测试。"""

import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.wechat import importer, wcdb
from app.wechat import tasks as wx_tasks
from app.wechat.locator import WeChatAccount

client = TestClient(app)


def _enable_direct() -> None:
    res = client.post("/api/wechat/direct", json={"enabled": True, "confirm": True})
    assert res.status_code == 200


def _make_v4_account(tmp_data: Path, name: str = "wxid_async_a") -> Path:
    account_dir = tmp_data / name
    (account_dir / "db_storage" / "message").mkdir(parents=True, exist_ok=True)
    return account_dir


def _wait_done(task_id: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        res = client.get(f"/api/wechat/tasks/{task_id}")
        assert res.status_code == 200
        body = res.json()
        if body["status"] != "running":
            return body
        time.sleep(0.02)
    raise AssertionError(f"任务 {task_id} 未在 {timeout}s 内结束")


def test_wechat_tasks_require_direct_enabled(tmp_data):
    db.init_db()
    account_dir = _make_v4_account(tmp_data)
    assert client.post("/api/wechat/tasks", json={"account_dir": str(account_dir)}).status_code == 403
    assert client.get("/api/wechat/tasks/missing").status_code == 403
    assert client.post("/api/wechat/tasks/missing/cancel").status_code == 403


def test_wechat_task_validation_errors(tmp_data):
    db.init_db()
    _enable_direct()
    bad_dir = tmp_data / "not_wechat"
    bad_dir.mkdir()
    assert client.post("/api/wechat/tasks", json={"account_dir": str(bad_dir)}).status_code == 400
    account_dir = _make_v4_account(tmp_data)
    assert (
        client.post(
            "/api/wechat/tasks", json={"account_dir": str(account_dir), "key_hex": "bad-hex"}
        ).status_code
        == 400
    )
    assert client.get("/api/wechat/tasks/nope").status_code == 404
    assert client.post("/api/wechat/tasks/nope/cancel").status_code == 404


def test_wechat_task_async_success_and_cleanup(tmp_data, monkeypatch):
    db.init_db()
    _enable_direct()
    account_dir = _make_v4_account(tmp_data)

    def fake_scan(db_storage, keys_file, log=print):
        keys_file.parent.mkdir(parents=True, exist_ok=True)
        keys_file.write_text('{"db_keys": {"a": "b"}}', encoding="utf-8")
        return {"a": "b"}

    monkeypatch.setattr(wcdb, "scan_keys", fake_scan)
    monkeypatch.setattr(wcdb, "decrypt_all", lambda *a, **k: {})
    monkeypatch.setattr(importer.reader40, "read_contacts", lambda *a, **k: [])
    monkeypatch.setattr(importer.reader40, "self_username", lambda *a, **k: "wxid_me")

    started = client.post("/api/wechat/tasks", json={"account_dir": str(account_dir)})
    assert started.status_code == 200
    task_id = started.json()["id"]
    final = _wait_done(task_id)
    assert final["status"] == "done"
    assert final["stage"] == "done"
    assert final["messages"] == 0
    assert not (tmp_data / "work" / "v4" / account_dir.name).exists()
    assert list((tmp_data / "work").rglob("keys*.json")) == []


def test_wechat_task_cancel_cleans_keys_and_single_flight(tmp_data, monkeypatch):
    db.init_db()
    _enable_direct()
    account_dir = _make_v4_account(tmp_data, "wxid_cancel_a")
    entered = threading.Event()
    release = threading.Event()

    def fake_scan(db_storage, keys_file, log=print):
        keys_file.parent.mkdir(parents=True, exist_ok=True)
        keys_file.write_text('{"db_keys": {"secret": "deadbeef"}}', encoding="utf-8")
        return {"secret": "deadbeef"}

    def slow_decrypt(db_storage, out_dir, keys_file, log=print):
        out_dir.mkdir(parents=True, exist_ok=True)
        entered.set()
        release.wait(timeout=5.0)
        return {}

    monkeypatch.setattr(wcdb, "scan_keys", fake_scan)
    monkeypatch.setattr(wcdb, "decrypt_all", slow_decrypt)
    monkeypatch.setattr(importer.reader40, "read_contacts", lambda *a, **k: [])

    res = client.post("/api/wechat/tasks", json={"account_dir": str(account_dir)})
    assert res.status_code == 200
    task_id = res.json()["id"]
    assert entered.wait(timeout=5.0)

    # 单飞保护：运行中再发起任务应返回 duplicate=True
    dup = client.post("/api/wechat/tasks", json={"account_dir": str(account_dir)})
    assert dup.status_code == 200
    assert dup.json()["id"] == task_id
    assert dup.json()["duplicate"] is True

    # 取消运行中的任务
    cancel_res = client.post(f"/api/wechat/tasks/{task_id}/cancel")
    assert cancel_res.status_code == 200
    release.set()

    final = _wait_done(task_id)
    assert final["status"] == "cancelled"
    assert wx_tasks.wait_idle(5.0)
    # 关键红线：取消路径仍必须销毁临时目录与密钥文件
    assert not (tmp_data / "work" / "v4" / account_dir.name).exists()
    assert list((tmp_data / "work").rglob("keys*.json")) == []


def test_wechat_task_error_records_message(tmp_data, monkeypatch):
    db.init_db()
    _enable_direct()
    account_dir = _make_v4_account(tmp_data, "wxid_err_a")

    def boom(db_storage, keys_file, log=print):
        raise wcdb.WcdbError("未检测到微信进程")

    monkeypatch.setattr(wcdb, "scan_keys", boom)
    res = client.post("/api/wechat/tasks", json={"account_dir": str(account_dir)})
    assert res.status_code == 200
    final = _wait_done(res.json()["id"])
    assert final["status"] == "error"
    assert "未检测到微信进程" in final["error"]
    assert not (tmp_data / "work" / "v4" / account_dir.name).exists()
