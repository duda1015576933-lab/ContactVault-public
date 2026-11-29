"""微信密钥与解密组件的边界行为。

密钥长度/格式错误必须在校验期就报中文错误，而不是等到连库时才炸；
解密组件的成功/失败路径用假 pywxdump 覆盖，保证错误文案可预期。
"""

import sys
import types
from pathlib import Path

import pytest

from app.wechat import decrypt, keys, wcdb


def _fake_pywxdump(decrypt_impl=None, key_impl=None):
    module = types.ModuleType("pywxdump")
    module.decrypt = types.SimpleNamespace(decrypt_database=decrypt_impl or (lambda *a: None))
    module.wx_utils = types.SimpleNamespace(
        get_wx_key_by_proc=key_impl or (lambda: "ab" * 32)
    )
    return module


def test_manual_provider_strips_surrounding_whitespace():
    provider = keys.ManualKeyProvider(f"  {'cd' * 32}  \n")
    assert provider.get_key(None) == bytes.fromhex("cd" * 32)


def test_manual_provider_rejects_non_hex_of_correct_length():
    with pytest.raises(keys.WeChatKeyError) as excinfo:
        keys.ManualKeyProvider("z" * 64)
    assert "64 位十六进制" in str(excinfo.value)


def test_key_to_hex_roundtrips():
    assert keys.key_to_hex(bytes.fromhex("0f" * 32)) == "0f" * 32


def test_process_provider_converts_hex_string(monkeypatch):
    monkeypatch.setitem(sys.modules, "pywxdump", _fake_pywxdump())
    assert keys.ProcessKeyProvider().get_key(None) == bytes.fromhex("ab" * 32)


def test_process_provider_passes_bytes_through(monkeypatch):
    raw = bytes(range(32))
    monkeypatch.setitem(
        sys.modules, "pywxdump", _fake_pywxdump(key_impl=lambda: raw)
    )
    assert keys.ProcessKeyProvider().get_key(None) == raw


def test_process_provider_wraps_lookup_failure(monkeypatch):
    def boom():
        raise RuntimeError("access denied")

    monkeypatch.setitem(sys.modules, "pywxdump", _fake_pywxdump(key_impl=boom))
    with pytest.raises(keys.WeChatKeyError) as excinfo:
        keys.ProcessKeyProvider().get_key(None)
    assert "管理员身份" in str(excinfo.value)


def test_decrypt_rejects_unknown_version(tmp_path):
    src = tmp_path / "enc.db"
    src.write_bytes(b"encrypted payload")
    with pytest.raises(decrypt.WeChatDecryptError) as excinfo:
        decrypt.decrypt_copy(src, tmp_path / "out.db", b"\x00" * 32, "2.6")
    assert "不支持的微信版本" in str(excinfo.value)


def test_decrypt_delegates_to_backend_and_creates_parent(tmp_path, monkeypatch):
    calls = []

    def fake_decrypt(src, dst, key_hex):
        calls.append((src, dst, key_hex))
        with open(dst, "wb") as handle:
            handle.write(b"SQLite format 3\x00decrypted")

    monkeypatch.setitem(
        sys.modules, "pywxdump", _fake_pywxdump(decrypt_impl=fake_decrypt)
    )
    src = tmp_path / "enc.db"
    src.write_bytes(b"encrypted payload")
    dst = tmp_path / "nested" / "out.db"

    result = decrypt.decrypt_copy(src, dst, bytes.fromhex("1a" * 32), "3.9")

    assert result == dst
    assert dst.read_bytes().startswith(decrypt.SQLITE_HEADER)
    assert calls == [(str(src), str(dst), "1a" * 32)]


def test_decrypt_wraps_backend_failure(tmp_path, monkeypatch):
    def boom(*args):
        raise RuntimeError("bad key")

    monkeypatch.setitem(sys.modules, "pywxdump", _fake_pywxdump(decrypt_impl=boom))
    src = tmp_path / "enc.db"
    src.write_bytes(b"encrypted payload")
    with pytest.raises(decrypt.WeChatDecryptError) as excinfo:
        decrypt.decrypt_copy(src, tmp_path / "out.db", b"\x00" * 32, "4.0")
    assert "请确认密钥正确" in str(excinfo.value)


def test_is_plain_sqlite_rejects_short_and_plain_files(tmp_path):
    short = tmp_path / "short.bin"
    short.write_bytes(b"SQLite")
    plain = tmp_path / "text.txt"
    plain.write_text("hello", encoding="utf-8")
    assert decrypt.is_plain_sqlite(short) is False
    assert decrypt.is_plain_sqlite(plain) is False


def _fake_wcdb_module(keys_payload: str):
    def scan(db_dir, keys_file):
        Path(keys_file).write_text(keys_payload, encoding="utf-8")

    return types.SimpleNamespace(
        _print=None,
        _scan_memory_raw_key=scan,
        decrypt_all=lambda db_dir, out_dir, keys_file: {"ok": True},
    )


def test_wcdb_scan_keys_uses_injected_loader(tmp_path):
    db_dir = tmp_path / "db"
    db_dir.mkdir()
    keys_file = tmp_path / "keys.json"
    module = _fake_wcdb_module('{"db_keys": {"a.db": "ff"}}')
    assert wcdb.scan_keys(db_dir, keys_file, loader=lambda: module) == {"a.db": "ff"}


def test_wcdb_scan_keys_requires_existing_db_dir(tmp_path):
    with pytest.raises(wcdb.WcdbError) as excinfo:
        wcdb.scan_keys(tmp_path / "missing", tmp_path / "keys.json", loader=lambda: None)
    assert "找不到数据库目录" in str(excinfo.value)


def test_wcdb_scan_keys_requires_scanned_key_file(tmp_path):
    db_dir = tmp_path / "db"
    db_dir.mkdir()
    module = types.SimpleNamespace(_print=None, _scan_memory_raw_key=lambda *a: None)
    with pytest.raises(wcdb.WcdbError) as excinfo:
        wcdb.scan_keys(db_dir, tmp_path / "keys.json", loader=lambda: module)
    assert "没有扫描到可用密钥" in str(excinfo.value)


def test_wcdb_decrypt_all_normalizes_non_dict_result(tmp_path):
    module = types.SimpleNamespace(
        _print=None, decrypt_all=lambda db_dir, out_dir, keys_file: ["bad"]
    )
    out = tmp_path / "out"
    assert wcdb.decrypt_all(tmp_path, out, tmp_path / "keys.json", loader=lambda: module) == {}
    assert out.is_dir()


def test_wcdb_load_rejects_missing_vendor(monkeypatch, tmp_path):
    monkeypatch.setattr(wcdb, "VENDOR", tmp_path / "nope.py")
    with pytest.raises(wcdb.WcdbError) as excinfo:
        wcdb._load()
    assert "缺少 4.0 解密组件" in str(excinfo.value)


def test_wcdb_load_rejects_unsupported_vendor_suffix(monkeypatch, tmp_path):
    vendor = tmp_path / "vendor.unknown"
    vendor.write_text("x = 1", encoding="utf-8")
    monkeypatch.setattr(wcdb, "VENDOR", vendor)
    with pytest.raises(wcdb.WcdbError) as excinfo:
        wcdb._load()
    assert "无法加载 4.0 解密组件" in str(excinfo.value)


def test_wcdb_load_imports_vendor_module(monkeypatch, tmp_path):
    vendor = tmp_path / "vendor.py"
    vendor.write_text("VALUE = 42", encoding="utf-8")
    monkeypatch.setattr(wcdb, "VENDOR", vendor)
    assert wcdb._load().VALUE == 42