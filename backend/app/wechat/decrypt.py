from __future__ import annotations

import shutil
from pathlib import Path

SQLITE_HEADER = b"SQLite format 3\x00"


class WeChatDecryptError(Exception):
    pass


def is_plain_sqlite(path: Path) -> bool:
    with open(path, "rb") as handle:
        return handle.read(16) == SQLITE_HEADER


def _backend_available() -> bool:
    try:
        import pywxdump  # type: ignore  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


def decrypt_copy(src: Path, dst: Path, key: bytes, version: str) -> Path:
    src = Path(src)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if is_plain_sqlite(src):
        shutil.copy2(src, dst)
        return dst
    if version not in {"3.9", "4.0"}:
        raise WeChatDecryptError(f"不支持的微信版本：{version}")
    if not _backend_available():
        raise WeChatDecryptError("解密组件不可用：请安装微信解密组件后重试")
    import pywxdump  # type: ignore

    try:
        pywxdump.decrypt.decrypt_database(str(src), str(dst), key.hex())
    except Exception as exc:  # noqa: BLE001
        raise WeChatDecryptError("解密失败：请确认密钥正确、微信版本受支持") from exc
    return dst