from __future__ import annotations

from typing import Protocol


class WeChatKeyError(Exception):
    pass


class KeyProvider(Protocol):
    def get_key(self, account) -> bytes: ...


class ManualKeyProvider:
    def __init__(self, key_hex: str):
        cleaned = key_hex.strip()
        if len(cleaned) != 64:
            raise WeChatKeyError("密钥必须是 64 位十六进制字符串（32 字节）")
        try:
            self._key = bytes.fromhex(cleaned)
        except ValueError as exc:
            raise WeChatKeyError("密钥必须是 64 位十六进制字符串（32 字节）") from exc

    def get_key(self, account) -> bytes:
        return self._key


class ProcessKeyProvider:
    def get_key(self, account) -> bytes:
        try:
            import pywxdump  # type: ignore
        except Exception as exc:  # noqa: BLE001
            raise WeChatKeyError(
                "取不到微信密钥：解密组件不可用，请安装解密组件后以管理员身份运行本软件，"
                "并确认微信已登录"
            ) from exc
        try:
            key = pywxdump.wx_utils.get_wx_key_by_proc()  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            raise WeChatKeyError(
                "取不到微信密钥：请以管理员身份运行本软件，并确认微信已登录后重试"
            ) from exc
        if isinstance(key, str):
            key = bytes.fromhex(key)
        return key


def key_to_hex(key: bytes) -> str:
    return key.hex()


def _unused(path: Path) -> None:
    _ = path