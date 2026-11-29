import pytest

from app import security


def test_dpapi_roundtrip():
    if not security.dpapi_available():
        pytest.skip("DPAPI 不可用")
    blob = security.protect(b"sk-test-123")
    assert blob != b"sk-test-123"
    assert security.unprotect(blob) == b"sk-test-123"


def test_unprotect_bad_blob_raises():
    with pytest.raises(security.SecretError):
        security.unprotect(b"not-a-dpapi-blob")


def test_protect_rejects_non_windows(monkeypatch):
    monkeypatch.setattr(security.sys, "platform", "linux")
    with pytest.raises(security.SecretError) as excinfo:
        security.protect(b"x")
    assert "不支持" in str(excinfo.value)


def test_unprotect_rejects_non_windows(monkeypatch):
    monkeypatch.setattr(security.sys, "platform", "linux")
    with pytest.raises(security.SecretError) as excinfo:
        security.unprotect(b"x")
    assert "不支持" in str(excinfo.value)


def test_dpapi_unavailable_when_crypt32_missing(monkeypatch):
    class NoWindll:
        def __getattr__(self, name):
            raise AttributeError(name)

    monkeypatch.setattr(security.ctypes, "windll", NoWindll())
    assert security.dpapi_available() is False