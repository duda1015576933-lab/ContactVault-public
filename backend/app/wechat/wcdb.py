from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

VENDOR = Path(__file__).parent / "vendor" / "wcdb_key_tool_windows.py"


class WcdbError(Exception):
    pass


def _load():
    if not VENDOR.exists():
        raise WcdbError("缺少 4.0 解密组件（vendor/wcdb_key_tool_windows.py）")
    spec = importlib.util.spec_from_file_location("wcdb_key_tool_windows", VENDOR)
    if spec is None or spec.loader is None:
        raise WcdbError("无法加载 4.0 解密组件")
    module = importlib.util.module_from_spec(spec)
    sys.modules["wcdb_key_tool_windows"] = module
    spec.loader.exec_module(module)
    return module


def scan_keys(db_dir: Path, keys_file: Path, log=print, loader=None) -> dict:
    module = (loader or _load)()
    db_dir = str(db_dir)
    if not Path(db_dir).is_dir():
        raise WcdbError(f"找不到数据库目录：{db_dir}")
    module._print = log  # type: ignore[attr-defined]
    module._scan_memory_raw_key(db_dir, str(keys_file))  # type: ignore[attr-defined]
    if not keys_file.exists():
        raise WcdbError("没有扫描到可用密钥：请确认微信已登录且以管理员身份运行")
    import json

    data = json.loads(keys_file.read_text(encoding="utf-8"))
    keys = (data.get("db_keys") if isinstance(data, dict) else None) or data
    return keys if isinstance(keys, dict) else {}


def decrypt_all(
    db_dir: Path, out_dir: Path, keys_file: Path, log=print, loader=None
) -> dict:
    module = (loader or _load)()
    out_dir.mkdir(parents=True, exist_ok=True)
    module._print = log  # type: ignore[attr-defined]
    result = module.decrypt_all(str(db_dir), str(out_dir), str(keys_file))  # type: ignore[attr-defined]
    return result if isinstance(result, dict) else {}