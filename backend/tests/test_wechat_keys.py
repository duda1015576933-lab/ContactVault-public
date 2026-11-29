import pytest

from app.wechat import keys


def test_manual_provider_accepts_64_hex_chars():
    assert keys.ManualKeyProvider("ab" * 32).get_key(None) == bytes.fromhex("ab" * 32)


def test_manual_provider_rejects_bad_length():
    with pytest.raises(keys.WeChatKeyError) as ei:
        keys.ManualKeyProvider("abcd")
    assert "64 位" in str(ei.value)


def test_process_provider_reports_missing_component(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "pywxdump":
            raise ImportError("no module")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(keys.WeChatKeyError) as ei:
        keys.ProcessKeyProvider().get_key(None)
    assert "解密组件" in str(ei.value)