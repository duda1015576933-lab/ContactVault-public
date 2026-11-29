"""微信 4.0 导入临时目录 / keys.json 清理测试。

覆盖的清理路径：
1. 成功导入后 work/v4/<account> 整个目录（含 keys.json）必须消失；
2. 扫描密钥或解密抛异常时，异常照常抛出，但临时目录同样被清理；
3. 进入扫描前先删除上一次残留的 keys.json（默认「不复用」），避免静默复用旧密钥；
4. 3.9 路径 work/decrypt/<account> 明文副本的清理语义（含 dry_run 保留）；
5. 孤儿目录清扫：导入收尾清扫 + EX-33「启动 lifespan 即清扫」（走线程池、异常不阻断启动）。

所有用例只使用 tmp_data（monkeypatch config.data_dir），不触碰真实用户数据。
"""

import logging
import os
import shutil
import threading
import time
from pathlib import Path

import anyio
import pytest
from fastapi.testclient import TestClient

from app import config, db
from app.main import app as main_app
from app.wechat import importer, wcdb
from app.wechat.locator import WeChatAccount

ACCOUNT_NAME = "wxid_me_a5ae"
SECRET = "s3cr3t-key-hex-9f2c"
LOGGER_NAME = "app.wechat.importer"


def _account(tmp_data) -> WeChatAccount:
    """构造最小 4.0 账号目录，data_dir 由 tmp_data 夹具指向临时目录。"""
    account_dir = tmp_data / ACCOUNT_NAME
    (account_dir / "db_storage" / "message").mkdir(parents=True, exist_ok=True)
    return WeChatAccount(version="4.0", root=tmp_data, account_dir=account_dir)


def _silence_readers(monkeypatch):
    """屏蔽真实 contact.db / 消息库读取，只验证临时目录生命周期。"""
    monkeypatch.setattr(importer.reader40, "read_contacts", lambda *a, **k: [])
    monkeypatch.setattr(importer.reader40, "self_username", lambda *a, **k: "wxid_me")
    monkeypatch.setattr(
        importer.reader40, "resolve_self_username", lambda *a, **k: "wxid_me"
    )


def _write_keys(keys_file) -> None:
    keys_file.parent.mkdir(parents=True, exist_ok=True)
    keys_file.write_text('{"db_keys": {"0000000000000000": "%s"}}' % SECRET, encoding="utf-8")


def _root(tmp_data):
    return tmp_data / "work" / "v4" / ACCOUNT_NAME


def test_success_import_removes_workdir_and_keys(tmp_data, monkeypatch):
    db.init_db()
    account = _account(tmp_data)
    workdir = tmp_data / "work"
    _silence_readers(monkeypatch)
    seen_keys_files = []

    def fake_scan(db_storage, keys_file, log=print):
        seen_keys_files.append(keys_file)
        _write_keys(keys_file)
        return {"0000000000000000": SECRET}

    monkeypatch.setattr(wcdb, "scan_keys", fake_scan)
    monkeypatch.setattr(wcdb, "decrypt_all", lambda *a, **k: {})

    with db.connect() as conn:
        summary = importer._import_40(conn, account, workdir)

    root = _root(tmp_data)
    assert summary.contacts == 0
    assert summary.messages == 0
    # 扫描确实发生在预期路径上，随后整个 root 被销毁
    assert [p.name for p in seen_keys_files] and seen_keys_files[0].parent == root
    assert list(root.glob("keys*.json")) == []
    assert not root.exists()
    # 整个 work 树下都不允许残留任何 keys.json
    assert list(workdir.rglob("keys*.json")) == []


def test_scan_failure_still_removes_keys_and_root(tmp_data, monkeypatch, caplog):
    db.init_db()
    account = _account(tmp_data)
    workdir = tmp_data / "work"

    def fake_scan(db_storage, keys_file, log=print):
        _write_keys(keys_file)
        raise wcdb.WcdbError("没有扫描到可用密钥")

    monkeypatch.setattr(wcdb, "scan_keys", fake_scan)

    caplog.set_level(logging.DEBUG, logger=LOGGER_NAME)
    root = _root(tmp_data)
    with db.connect() as conn:
        with pytest.raises(wcdb.WcdbError, match="没有扫描到可用密钥"):
            importer._import_40(conn, account, workdir)

    # 失败路径：keys.json 与整个临时目录都必须消失
    assert list(root.glob("keys*.json")) == []
    assert not root.exists()
    assert list(workdir.rglob("keys*.json")) == []
    # 失败必须留下「已清理临时密钥文件」告警，且不得泄漏密钥内容
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any("已清理临时密钥文件" in r.getMessage() for r in warnings)
    assert SECRET not in caplog.text


def test_decrypt_failure_still_removes_keys_and_root(tmp_data, monkeypatch, caplog):
    db.init_db()
    account = _account(tmp_data)
    workdir = tmp_data / "work"

    def fake_scan(db_storage, keys_file, log=print):
        _write_keys(keys_file)
        return {"0000000000000000": SECRET}

    def fake_decrypt(db_storage, out_dir, keys_file, log=print):
        raise RuntimeError("解密失败")

    monkeypatch.setattr(wcdb, "scan_keys", fake_scan)
    monkeypatch.setattr(wcdb, "decrypt_all", fake_decrypt)

    caplog.set_level(logging.DEBUG, logger=LOGGER_NAME)
    root = _root(tmp_data)
    with db.connect() as conn:
        with pytest.raises(RuntimeError, match="解密失败"):
            importer._import_40(conn, account, workdir)

    assert list(root.glob("keys*.json")) == []
    assert not root.exists()
    assert list(workdir.rglob("keys*.json")) == []
    assert any(
        "已清理临时密钥文件" in r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING
    )
    assert SECRET not in caplog.text


def test_stale_keys_file_is_deleted_before_scan(tmp_data, monkeypatch):
    """预置上次残留的 keys.json：进入扫描前必须已被删除，不能静默复用。"""
    db.init_db()
    account = _account(tmp_data)
    workdir = tmp_data / "work"
    _silence_readers(monkeypatch)

    root = _root(tmp_data)
    root.mkdir(parents=True, exist_ok=True)
    stale = root / "keys.json"
    stale.write_text('{"db_keys": {"stale": "old-key-hex"}}', encoding="utf-8")
    assert stale.exists()

    observed = {}

    def fake_scan(db_storage, keys_file, log=print):
        # 记录扫描被调用那一刻的现场：旧文件应已不存在，scan 才可能重新生成
        observed["called"] = True
        observed["existed_at_scan"] = keys_file.exists()
        _write_keys(keys_file)
        return {"0000000000000000": SECRET}

    monkeypatch.setattr(wcdb, "scan_keys", fake_scan)
    monkeypatch.setattr(wcdb, "decrypt_all", lambda *a, **k: {})

    with db.connect() as conn:
        importer._import_40(conn, account, workdir)

    assert observed == {"called": True, "existed_at_scan": False}
    assert not root.exists()


def test_scan_receives_sibling_keys_path_under_account_root(tmp_data, monkeypatch):
    """keys.json 必须落在 work/v4/<account>/ 下，清理时才能被 root 一并删除。"""
    db.init_db()
    account = _account(tmp_data)
    workdir = tmp_data / "work"
    _silence_readers(monkeypatch)
    captured = []

    def fake_scan(db_storage, keys_file, log=print):
        captured.append((db_storage, keys_file))
        _write_keys(keys_file)
        return {}

    monkeypatch.setattr(wcdb, "scan_keys", fake_scan)
    monkeypatch.setattr(wcdb, "decrypt_all", lambda *a, **k: {})

    with db.connect() as conn:
        importer._import_40(conn, account, workdir)

    assert len(captured) == 1
    db_storage, keys_file = captured[0]
    assert db_storage == account.account_dir / "db_storage"
    assert keys_file.parent == _root(tmp_data) and keys_file.name.startswith("keys-")
    # 收尾后 work/v4 下不应再有账号目录
    assert not (_root(tmp_data)).exists()
    assert all(not p.exists() for p in workdir.rglob("*.json"))


def test_import_account_40_entry_uses_cleanup(tmp_data, monkeypatch):
    """从 import_account 入口进入 4.0 分支，同样必须清理临时目录。"""
    db.init_db()
    account = _account(tmp_data)
    workdir = tmp_data / "work"
    _silence_readers(monkeypatch)

    def fake_scan(db_storage, keys_file, log=print):
        _write_keys(keys_file)
        return {}

    monkeypatch.setattr(wcdb, "scan_keys", fake_scan)
    monkeypatch.setattr(wcdb, "decrypt_all", lambda *a, **k: {})

    with db.connect() as conn:
        summary = importer.import_account(conn, account, provider=None, workdir=workdir)

    assert summary.contacts == 0
    assert not _root(tmp_data).exists()
    assert list(workdir.rglob("keys*.json")) == []
    # 数据目录必须是 tmp_data，确保整个文件从未落到真实 %LOCALAPPDATA%
    assert config.data_dir() == tmp_data


# ---------------------------------------------------------------------------
# D-3：3.9 路径（work/decrypt/<account> 明文副本）的清理语义
# ---------------------------------------------------------------------------


class _KeyProvider:
    """3.9 路径只要求 provider.get_key；真解密由 fake_copy 替代。"""

    def get_key(self, account):
        return b"0" * 32


def _account_39(tmp_data) -> WeChatAccount:
    account_dir = tmp_data / ACCOUNT_NAME
    (account_dir / "Msg" / "Multi").mkdir(parents=True, exist_ok=True)
    (account_dir / "Msg" / "Multi" / "MSG0.db").write_bytes(b"cipher")
    return WeChatAccount(version="3.9", root=tmp_data, account_dir=account_dir)


def _decrypt_dir(tmp_data):
    return tmp_data / "work" / "decrypt" / ACCOUNT_NAME


def _patch_39(monkeypatch):
    """伪造 3.9 解密与读取：只关心解密目录是否留下明文副本。"""
    written = []

    def fake_copy(src, dst, key, version):
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"decrypted-plaintext-db")
        written.append(Path(dst))
        return dst

    monkeypatch.setattr(importer.decrypt, "decrypt_copy", fake_copy)
    monkeypatch.setattr(importer.reader, "read_contacts", lambda *a, **k: [])
    monkeypatch.setattr(importer.reader, "read_messages", lambda *a, **k: [])
    monkeypatch.setattr(importer.reader, "max_rowid", lambda *a, **k: 0)
    return written


def test_39_success_import_removes_decrypt_copy(tmp_data, monkeypatch):
    db.init_db()
    account = _account_39(tmp_data)
    workdir = tmp_data / "work"
    written = _patch_39(monkeypatch)

    with db.connect() as conn:
        summary = importer.import_account(
            conn, account, provider=_KeyProvider(), workdir=workdir
        )

    assert summary.contacts == 0
    assert summary.messages == 0
    # 解密确实落过盘（否则「清理成功」无意义），随后整个账号目录被删除
    assert written and all(p.exists() is False for p in written)
    assert not _decrypt_dir(tmp_data).exists()
    assert list(workdir.rglob("*.db")) == []


def test_39_reader_failure_still_removes_decrypt_copy(tmp_data, monkeypatch):
    db.init_db()
    account = _account_39(tmp_data)
    workdir = tmp_data / "work"
    _patch_39(monkeypatch)

    def boom(*args, **kwargs):
        raise RuntimeError("读取联系人失败")

    monkeypatch.setattr(importer.reader, "read_contacts", boom)

    with db.connect() as conn:
        with pytest.raises(RuntimeError, match="读取联系人失败"):
            importer.import_account(
                conn, account, provider=_KeyProvider(), workdir=workdir
            )

    # 异常路径：明文副本不能残留
    assert not _decrypt_dir(tmp_data).exists()
    assert list(workdir.rglob("*.db")) == []


def test_39_dry_run_keeps_decrypt_copy(tmp_data, monkeypatch):
    """dry_run 的语义就是保留解密结果，供用户预览后决定是否正式导入。"""
    db.init_db()
    account = _account_39(tmp_data)
    workdir = tmp_data / "work"
    _patch_39(monkeypatch)

    with db.connect() as conn:
        summary = importer.import_account(
            conn, account, provider=_KeyProvider(), workdir=workdir, dry_run=True
        )

    assert summary.messages == 0
    kept = _decrypt_dir(tmp_data) / "MSG0.db"
    assert kept.is_file()
    assert kept.read_bytes() == b"decrypted-plaintext-db"


def test_39_cleanup_failure_warns_and_falls_back(tmp_data, monkeypatch, caplog):
    """首次 rmtree 失败不得静默：要告警路径，再用 ignore_errors 兜底删除。"""
    db.init_db()
    account = _account_39(tmp_data)
    workdir = tmp_data / "work"
    _patch_39(monkeypatch)

    real_rmtree = shutil.rmtree
    calls = []

    def flaky_rmtree(path, ignore_errors=False):
        calls.append((Path(path), ignore_errors))
        if len(calls) == 1:
            raise PermissionError("文件句柄未释放")
        real_rmtree(path, ignore_errors=ignore_errors)

    monkeypatch.setattr(shutil, "rmtree", flaky_rmtree)
    caplog.set_level(logging.DEBUG, logger=LOGGER_NAME)

    with db.connect() as conn:
        importer.import_account(
            conn, account, provider=_KeyProvider(), workdir=workdir
        )

    expected = _decrypt_dir(tmp_data)
    assert calls == [(expected, False), (expected, True)]
    assert not expected.exists()
    assert any(
        "解密目录清理失败" in r.getMessage() and str(expected) in r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING
    )
    # 告警只允许出现路径，绝不能带出解密后的库内容
    assert "decrypted-plaintext-db" not in caplog.text

def test_40_keys_filename_is_run_scoped(tmp_data, monkeypatch):
    """EX-25：密钥文件名必须带 pid 与时间戳，强杀残留才能被识别为孤儿。"""
    import re

    db.init_db()
    account = _account(tmp_data)
    workdir = tmp_data / "work"
    _silence_readers(monkeypatch)
    captured = []

    def fake_scan(db_storage, keys_file, log=print):
        captured.append(keys_file)
        _write_keys(keys_file)
        return {}

    monkeypatch.setattr(wcdb, "scan_keys", fake_scan)
    monkeypatch.setattr(wcdb, "decrypt_all", lambda *a, **k: {})

    with db.connect() as conn:
        importer._import_40(conn, account, workdir)

    assert len(captured) == 1
    assert re.fullmatch(r"keys-\d+-\d+\.json", captured[0].name), captured[0].name


def test_sweep_removes_stale_v4_dir(tmp_data, monkeypatch):
    """EX-25：超时的孤儿目录被清扫，且不碰数据库与 uploads。"""
    import os

    db.init_db()
    uploads = config.data_dir() / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    keep = uploads / "chat.csv"
    keep.write_text("x", encoding="utf-8")

    orphan = config.data_dir() / "work" / "v4" / "wxid_orphan"
    orphan.mkdir(parents=True, exist_ok=True)
    (orphan / "keys-1-1.json").write_text("{}", encoding="utf-8")
    old = 1_700_000_000
    os.utime(orphan, (old, old))

    fresh = config.data_dir() / "work" / "v4" / "wxid_fresh"
    fresh.mkdir(parents=True, exist_ok=True)
    (fresh / "keys-2-2.json").write_text("{}", encoding="utf-8")

    importer._sweep_stale_workdirs(max_age_s=1800)

    assert not orphan.exists()
    assert fresh.exists()
    assert keep.exists()
    with db.connect() as conn:
        assert conn.execute("select count(*) from settings").fetchone()[0] >= 0


# ---------------------------------------------------------------------------
# EX-33：lifespan 启动阶段必须执行一次孤儿目录清扫（「启动即清扫」）
# ---------------------------------------------------------------------------


def _make_orphan(root):
    """在 work/v4 下造一个 mtime 早于 30 分钟阈值的孤儿目录。"""
    orphan = root / "work" / "v4" / "wxid_orphan"
    orphan.mkdir(parents=True)
    (orphan / "keys-777-1.json").write_text("{}", encoding="utf-8")
    stale = time.time() - 40 * 60  # 40 分钟前，超过默认 30 分钟阈值
    os.utime(orphan, (stale, stale))
    return orphan


def _make_fresh(root):
    """在 work/v4 下造一个刚创建、未超时的目录（必须被保留）。"""
    fresh = root / "work" / "v4" / "wxid_fresh"
    fresh.mkdir(parents=True)
    (fresh / "keys-778-1.json").write_text("{}", encoding="utf-8")
    return fresh


def test_lifespan_startup_sweeps_stale_v4_dir(tmp_data):
    """EX-33：启动 lifespan 后，超时孤儿目录被删，新鲜目录（含密钥文件）保留。"""
    orphan = _make_orphan(tmp_data)
    fresh = _make_fresh(tmp_data)
    assert orphan.exists() and fresh.exists()

    # 用 with 驱动真实 lifespan；启动阶段内部会调用一次清扫
    with TestClient(main_app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}

    assert not orphan.exists(), "超过 30 分钟的孤儿目录必须在启动时被清扫"
    assert fresh.exists(), "未超时的目录不得被删除"
    assert (fresh / "keys-778-1.json").exists()


def test_lifespan_startup_sweep_runs_off_event_loop(tmp_data, monkeypatch):
    """EX-33：清扫必须丢到线程池（anyio.to_thread.run_sync），不阻塞事件循环。"""
    real_run_sync = anyio.to_thread.run_sync
    pooled = []
    seen_threads = []

    async def recording_run_sync(func, *args, **kwargs):
        pooled.append(func)
        return await real_run_sync(func, *args, **kwargs)

    def spy_sweep(*args, **kwargs):
        # start_sweep 按模块属性查找，因此打在 importer 上即可生效
        seen_threads.append(threading.current_thread().name)
        return real_sweep(*args, **kwargs)

    real_sweep = importer._sweep_stale_workdirs
    monkeypatch.setattr(importer, "_sweep_stale_workdirs", spy_sweep)
    monkeypatch.setattr(anyio.to_thread, "run_sync", recording_run_sync)

    with TestClient(main_app) as client:
        assert client.get("/api/health").status_code == 200

    assert spy_sweep in pooled, "清扫未被 anyio.to_thread.run_sync 调度"
    assert seen_threads, "清扫函数未被调用"
    assert seen_threads[0] != threading.current_thread().name, "清扫不得在测试主线程执行"


def test_lifespan_startup_sweep_failure_does_not_block_startup(tmp_data, monkeypatch, caplog):
    """EX-33：清扫抛异常时必须被吞掉并记 WARNING，应用仍能完成启动。"""
    def boom(*args, **kwargs):
        raise OSError("work/v4 遍历失败（模拟句柄未释放）")

    monkeypatch.setattr(importer, "_sweep_stale_workdirs", boom)
    caplog.set_level(logging.WARNING, logger="app.main")

    # lifespan 不得把异常抛出来（否则 TestClient 构造阶段就会失败）
    with TestClient(main_app) as client:
        assert client.get("/api/health").status_code == 200

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any("启动清扫" in r.getMessage() for r in warnings), "清扫失败必须留 WARNING"
    assert any(r.exc_info for r in warnings), "失败告警需带堆栈，便于定位残留原因"
