from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes


class SecretError(Exception):
    pass


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


CRYPTPROTECT_UI_FORBIDDEN = 0x01


def dpapi_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        ctypes.windll.crypt32  # noqa: B018
    except (AttributeError, OSError):
        return False
    return True


def _blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _take(out: _DATA_BLOB) -> bytes:
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def protect(data: bytes) -> bytes:
    if not dpapi_available():
        raise SecretError("当前系统不支持 DPAPI 加密")
    src, _alive = _blob(data)
    out = _DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(src), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)
    )
    if not ok:  # pragma: no cover - 需要 mock ctypes 结构体，无业务分支
        raise SecretError("加密失败")
    return _take(out)


def unprotect(blob: bytes) -> bytes:
    if not dpapi_available():
        raise SecretError("当前系统不支持 DPAPI 解密")
    src, _alive = _blob(blob)
    out = _DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(src), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)
    )
    if not ok:  # pragma: no cover - 需要 mock ctypes 结构体，无业务分支
        raise SecretError("解密失败：密钥文件可能已损坏或由其他用户加密")
    return _take(out)