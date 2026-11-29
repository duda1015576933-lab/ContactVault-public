import sqlite3
from pathlib import Path

import pytest

from app.wechat import decrypt


def _mk_sqlite(p: Path):
    conn = sqlite3.connect(p)
    conn.execute("create table t(x integer)")
    conn.commit()
    conn.close()


def test_plain_sqlite_is_detected(tmp_path):
    p = tmp_path / "plain.db"
    _mk_sqlite(p)
    assert decrypt.is_plain_sqlite(p) is True


def test_plain_file_is_copied_and_original_untouched(tmp_path):
    src = tmp_path / "plain.db"
    _mk_sqlite(src)
    before = src.read_bytes()
    out = decrypt.decrypt_copy(src, tmp_path / "out.db", b"\x00" * 32, "3.9")
    assert out.read_bytes() == before
    assert src.read_bytes() == before


def test_encrypted_without_backend_raises_chinese_error(tmp_path, monkeypatch):
    src = tmp_path / "enc.db"
    src.write_bytes(b"not a sqlite header" * 10)
    monkeypatch.setattr(decrypt, "_backend_available", lambda: False)
    with pytest.raises(decrypt.WeChatDecryptError) as ei:
        decrypt.decrypt_copy(src, tmp_path / "out.db", b"\x00" * 32, "4.0")
    assert "解密组件不可用" in str(ei.value)