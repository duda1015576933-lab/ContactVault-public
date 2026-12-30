import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest

from app import config


@pytest.fixture
def tmp_data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "data_dir", lambda: tmp_path)
    return tmp_path


@pytest.fixture(autouse=True)
def _drain_task_queue(tmp_path):
    """清空跨用例遗留队列，并在收尾时等后台 worker 空闲。

    刻意依赖 tmp_path：pytest 会先完成本夹具 teardown，再销毁临时目录，
    否则 worker 可能在库被删的瞬间写入，产生未处理线程异常。
    """
    from app.extract import tasks as tasks_module
    from app.wechat import tasks as wechat_tasks

    def _clear() -> None:
        with tasks_module._QUEUE_COND:
            tasks_module._QUEUE.clear()
            tasks_module._PAUSED = False
            tasks_module._QUEUE_COND.notify_all()

    _clear()
    wechat_tasks.reset()
    yield
    _clear()
    if not tasks_module.wait_idle(10.0):
        raise AssertionError("后台抽取 worker 未在 10s 内空闲：用例收尾与线程生命期不匹配")
    if not wechat_tasks.wait_idle(10.0):
        raise AssertionError("后台微信导入 worker 未在 10s 内空闲：用例收尾与线程生命期不匹配")
    wechat_tasks.reset()


@pytest.fixture(autouse=True)
def _reset_process_state():
    """lock.py::_state 与 extract.py::_PROVIDER 是进程级单例，测试间必须归零。"""
    from app.api import extract as extract_api
    from app.api import lock as lock_api

    lock_api.reset()
    extract_api.set_provider(None)
    try:
        yield
    finally:
        lock_api.reset()
        extract_api.set_provider(None)