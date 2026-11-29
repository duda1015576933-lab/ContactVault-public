"""Phase C 集成测试的公共辅助（无副作用，可被同目录用例直接 import）。

conftest.py 会把本目录加入 sys.path，因此 `from _it_helpers import ...` 稳定可用。
"""

from __future__ import annotations

import json
import time
from datetime import date, timedelta

from app.extract import provider as provider_mod

TERMINAL = ("done", "error", "cancelled", "interrupted")


def chat_rows(days_ago: int = 3) -> list[tuple[str, str, str]]:
    """两条能抽出事实的合成聊天：一条「我」，一条「对方」。"""
    stamp = (date.today() - timedelta(days=days_ago)).isoformat()
    return [
        (f"{stamp}T09:00:00", "我", "最近怎么样"),
        (f"{stamp}T09:01:00", "对方", "最近在准备科目三，天天练车，紫外线过敏又犯了"),
    ]


def filler_rows(count: int, days_ago: int = 5) -> list[tuple[str, str, str]]:
    """生成 count 条时间递增的占位消息（用于把抽取切成多个 chunk）。"""
    stamp = (date.today() - timedelta(days=days_ago)).isoformat()
    rows: list[tuple[str, str, str]] = []
    for index in range(count):
        rows.append(
            (
                f"{stamp}T{8 + index // 3600:02d}:{(index // 60) % 60:02d}:{index % 60:02d}",
                "对方",
                f"第 {index} 条测试消息，用于切分切片",
            )
        )
    return rows


def csv_text(rows: list[tuple[str, str, str]]) -> str:
    lines = ["时间,发送人,内容"]
    for ts, sender, text in rows:
        lines.append(f"{ts.replace('T', ' ')},{sender},{text}")
    return "\n".join(lines) + "\n"


class ScriptedProvider:
    """可编排的抽取模型替身。

    - items：正常抽取时返回的候选事实
    - gate：阻塞在 complete() 上，便于观察 running 状态与取消
    - delay：每次调用耗时，用于制造真实的并发写窗口
    - error：抛出后走任务失败分支
    """

    name = "scripted"

    def __init__(self, items=None, keep=None, gate=None, delay: float = 0.0, error=None):
        self.items = items or []
        self.keep = keep
        self.gate = gate
        self.delay = delay
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if self.gate is not None:
            assert self.gate.wait(20), "测试闸门未被打开，抽取线程可能已卡死"
        if self.delay:
            time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        if system == provider_mod.VERIFY_SYSTEM_PROMPT:
            approved = self.keep if self.keep is not None else list(range(1, len(self.items) + 1))
            return json.dumps({"keep": approved})
        return json.dumps({"items": self.items}, ensure_ascii=False)


def wait_until(predicate, timeout: float = 15.0, interval: float = 0.05, message: str = ""):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"等待超时（{timeout}s）：{message}；最后观测={last!r}")


def wait_task(client, task_id: str, timeout: float = 20.0, statuses=TERMINAL) -> dict:
    """轮询任务状态，直到进入终态；返回最后的响应体。"""
    snapshot: dict | None = None

    def _probe():
        nonlocal snapshot
        response = client.get(f"/api/extract/tasks/{task_id}")
        assert response.status_code == 200, response.text
        snapshot = response.json()
        return snapshot if snapshot["status"] in statuses else None

    wait_until(_probe, timeout=timeout, message=f"任务 {task_id} 未进入 {statuses}")
    assert snapshot is not None
    return snapshot


def wait_status(client, task_id: str, status: str, timeout: float = 20.0) -> dict:
    return wait_task(client, task_id, timeout=timeout, statuses=(status,))


def upload_csv(client, name: str = "chat.csv", rows=None) -> dict:
    body = csv_text(rows or chat_rows()).encode("utf-8")
    response = client.post(
        f"/api/import/upload?name={name}",
        content=body,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 200, response.text
    return response.json()