"""忘记应用锁 PIN 时，在本机删除锁配置。

用法（在项目根目录）：
    python scripts/reset-lock.py

需要先完全退出 ContactVault。此脚本只删除 PIN 与超时设置，不动联系人数据。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import config, db  # noqa: E402


def main() -> int:
    path = config.db_path()
    if not path.exists():
        print(f"没有找到数据库：{path}")
        return 1
    conn = db.connect()
    try:
        rows = conn.execute(
            "delete from settings where key in ('lock_pin', 'lock_timeout_minutes')"
        ).rowcount
        conn.commit()
    finally:
        conn.close()
    if rows:
        print(f"已清除应用锁配置（{rows} 项）。重新启动 ContactVault 即可。")
    else:
        print("没有启用应用锁，无需重置。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())