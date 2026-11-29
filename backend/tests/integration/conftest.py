"""Phase C 集成测试共享夹具。

约定：
- 每个用例用 tmp_path 新建数据库，通过环境变量 CONTACTVAULT_DATA_DIR 隔离；
  后台抽取 worker 线程同样经 config.data_dir() 取路径，因此绝不会碰到真实档案库。
- 所有 HTTP 用例用 `with TestClient(app)`，从而真实执行 lifespan
  （init_db / refresh_last_contact / mark_interrupted / purge_old）。
- 进程级单例（lock._state / extract._PROVIDER）由上级 conftest 的 autouse 夹具重置，
  任务队列同样由上级 conftest 统一清理（含「等 worker 空闲」），这里不再重复定义。
"""

from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(__file__))

from _it_helpers import ScriptedProvider, chat_rows  # noqa: E402


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    """隔离数据目录：db_path()/uploads/backups 全部落在 tmp_path 下。"""
    monkeypatch.setenv("CONTACTVAULT_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def client(app_env):
    """带 lifespan 的 TestClient（Host 默认 testserver，在白名单内）。"""
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def raw_client(app_env):
    """不抛出服务端异常的 TestClient：用于把 500（D-01）作为事实断言。"""
    from app.main import app

    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def seed(app_env):
    """写入一个联系人与两条聊天消息，返回 contact_id。"""
    from app import db
    from app.repo import contacts as repo_contacts
    from app.repo import messages as repo_messages
    from app.repo import sources as repo_sources

    db.init_db()

    def _seed(name: str = "集成测试-张三", rows=None) -> int:
        with db.connect() as conn:
            contact_id = repo_contacts.create_contact(conn, name)
            source_id = repo_sources.get_or_create_source(conn, "csv", "fixture.csv")
            repo_messages.insert_messages(conn, contact_id, source_id, rows or chat_rows())
        return contact_id

    return _seed


@pytest.fixture
def fake_provider():
    """返回一个脚本化模型工厂，用例自行决定返回什么事实。"""
    def _build(**kwargs):
        return ScriptedProvider(**kwargs)

    return _build