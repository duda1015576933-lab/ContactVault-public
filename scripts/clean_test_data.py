"""清理/隐藏测试与示例数据（N-02）。

用法：
  python scripts/clean_test_data.py            # 只列出候选，不改数据
  python scripts/clean_test_data.py --mark-demo # 把测试数据标成 demo（对用户隐藏，可恢复）
  python scripts/clean_test_data.py --apply     # 真正删除（联系人 + 消息 + 画像 + 时间线）
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import db  # noqa: E402
from app.repo import contacts as rc  # noqa: E402

TEST_NAMES = ("张三", "chat_utf8", "test", "测试", "demo")


def candidates(conn):
    rows = conn.execute(
        "select id, primary_name, is_demo, tier from contacts where archived = 0"
    ).fetchall()
    out = []
    for row in rows:
        name = row["primary_name"] or ""
        low = name.lower()
        if row["is_demo"] or "示例" in name or any(key in low for key in TEST_NAMES):
            out.append(row)
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="真正删除")
    parser.add_argument("--mark-demo", action="store_true", help="标记为 demo（隐藏）")
    args = parser.parse_args()

    db.init_db()
    with db.connect() as conn:
        rows = candidates(conn)
        if not rows:
            print("没有发现测试/示例数据")
            return
        print(f"发现 {len(rows)} 条候选：")
        for row in rows:
            print(f"  id={row['id']:<6} name={row['primary_name']!r} demo={row['is_demo']} tier={row['tier']}")

        if args.apply:
            for row in rows:
                rc.delete_contact(conn, row["id"], purge_messages=True)
            print(f"已删除 {len(rows)} 条")
        elif args.mark_demo:
            for row in rows:
                rc.set_demo(conn, row["id"], True)
            print(f"已标记 {len(rows)} 条为示例（列表默认不显示）")
        else:
            print("\n未做修改。加 --mark-demo 隐藏，加 --apply 删除。")


if __name__ == "__main__":
    main()
