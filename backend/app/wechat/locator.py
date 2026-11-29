from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class UnsupportedWeChatLayout(Exception):
    pass


@dataclass(frozen=True)
class WeChatAccount:
    version: str
    root: Path
    account_dir: Path


def _classify(path: Path) -> str | None:
    if not path.is_dir() or not path.name.startswith("wxid_"):
        return None
    if (path / "Msg" / "Multi").is_dir():
        return "3.9"
    if (path / "db_storage" / "message").is_dir():
        return "4.0"
    return None


def locate_accounts(root: Path) -> list[WeChatAccount]:
    root = Path(root)
    found: list[WeChatAccount] = []
    direct = _classify(root)
    if direct:
        return [WeChatAccount(version=direct, root=root, account_dir=root)]
    for candidate in sorted(root.rglob("wxid_*")):
        version = _classify(candidate)
        if version:
            found.append(WeChatAccount(version=version, root=root, account_dir=candidate))
    if not found:
        raise UnsupportedWeChatLayout(
            "未找到微信数据目录，请选择 WeChat Files 或 xwechat_files 根目录"
        )
    return found


def default_roots() -> list[Path]:
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    candidates = [
        home / "Documents" / "WeChat Files",
        home / "Documents" / "xwechat_files",
    ]
    return [p for p in candidates if p.exists()]