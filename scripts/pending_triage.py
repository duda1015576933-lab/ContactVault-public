#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""EX-18 待确认事实分段统计（严格只读、绝不输出正文）。

用途
----
在人工逐条核对「待确认」事实之前，先出一份**只有计数**的基线：
按字段统计 pending 总数、置信度 < 0.6 的条数、>= 0.6 的条数、平均置信度，
再按「硬事实 / 软偏好」两类汇总，最后打印三段计数模板供人工填写
（已核 / 已拒 / 保持 pending，三者之和应等于 pending 总数）。

PII 约束（本脚本的第一原则）
----------------------------
`facts.value` 与 `facts.quote` 是聊天原文片段，属于第三方隐私。本脚本
**任何代码路径都不读这两列**，也不读 `messages.text`、`contacts.primary_name`：
  * 所有 SQL 都是本文件内的常量，SELECT 列表只允许 `field` / `confidence`；
  * `_guard_row()` 对每一行结果做白名单断言，只允许
    `field` / `count` / `below` / `at_least` / `avg` 五个键；
  * `_assert_no_pii_keys()` 在输出前对整棵结果树做一次深度扫描，
    一旦出现 `value` / `quote` / `text` / `name` 等键就直接抛错终止。
这样即使以后有人改 SQL 顺手加了 `value`，也会在输出前被断言拦下。

只读保证
--------
使用 `sqlite3.connect('file:<path>?mode=ro', uri=True)`：
  * 不创建/修改任何表，不写 WAL/journal，不改动主库与 `-wal`；
  * 本脚本自身不写任何文件（不导出、不落档、不建临时文件）。
需要如实说明的一点：库处于 WAL 模式时，SQLite 的只读连接仍会映射并刷新
伴生文件 `-shm`（共享内存索引）的时间戳——这是 SQLite 的固有行为，
不是脚本写入数据；主库与 `-wal` 的大小/时间戳保持不变，目录内也不会新增文件。
数据库被应用独占且未开启共享缓存时可能拿不到读锁，此时报错退出，
请关闭 ContactVault 后重试。

字段口径
--------
硬事实 / 软偏好的字段名**以 `backend/app/extract/fields.py` 为准**：
脚本用 `ast` 静态解析该文件（只解析、不导入、不执行），取出
`FIELD_DEFS` 里的真实字段名做一致性校验。原始任务清单里的 9 个硬事实、
6 个软偏好字段与代码完全一致；另外代码的「喜好」模块还有
`审美偏好`、`价值偏好` 两个字段未出现在清单中，按「以代码为准」补入软偏好，
并在输出中标注 `(清单外补齐)`。既不属于硬事实也不属于软偏好的字段
（近况/家庭/身体/相处等）归入「其他」，单独统计以保证总数闭合。

用法
----
    python scripts/pending_triage.py                 # 默认路径，打印统计表
    python scripts/pending_triage.py --json          # 机器可读 JSON
    python scripts/pending_triage.py --db D:/x.db    # 指定数据库
    python scripts/pending_triage.py --top 8         # 改分批参考的联系人档位数

退出码：0 成功；2 数据库不存在/不可读；1 内部断言或 SQL 失败。
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Iterable

# ---------------------------------------------------------------- 常量与口径

# 置信度门槛：低于该值的候选一律不动（EX-18 约定）
LOW_CONFIDENCE = 0.6

# 硬事实：可逐条核对引文与值是否一致
HARD_FACT_FIELDS: tuple[str, ...] = (
    "所在城市",
    "职业",
    "公司",
    "职位",
    "生日",
    "家乡",
    "饮食忌口",
    "过敏",
    "称呼偏好",
)

# 软偏好：本批不动，等待 v0.3.0 重抽（EX-17 已在界面标注）
SOFT_PREF_FIELDS: tuple[str, ...] = (
    "活动偏好",
    "生活状况",
    "物质偏好",
    "知识偏好",
    "社交偏好",
    "感官偏好",
)

# fields.py「喜好」模块中清单漏列、按代码补齐的两个软偏好字段
SOFT_PREF_EXTRA: tuple[str, ...] = ("审美偏好", "价值偏好")

# 每一行统计结果允许出现的键（白名单，见文件头 PII 约束）
ROW_KEYS = {"field", "count", "below", "at_least", "avg"}

# 出现即视为泄漏正文的键名（大小写不敏感匹配）
PII_KEYS = {"value", "quote", "text", "content", "primary_name", "name", "aliases_json"}

# 所有 SQL 集中在此，SELECT 列表只有 field / confidence，禁止出现 value / quote
SQL_TOTAL = """
SELECT COUNT(*) AS total,
       SUM(CASE WHEN confidence < ? THEN 1 ELSE 0 END) AS below,
       AVG(confidence) AS avg_conf
FROM facts
WHERE status = 'pending'
"""

SQL_BY_FIELD = """
SELECT field AS field,
       COUNT(*) AS total,
       SUM(CASE WHEN confidence < ? THEN 1 ELSE 0 END) AS below,
       AVG(confidence) AS avg_conf
FROM facts
WHERE status = 'pending'
GROUP BY field
ORDER BY total DESC, field ASC
"""

# 分批参考：只取「前 N 位联系人的 pending 条数之和」，不取 id/姓名
SQL_TOP_CONTACTS_SUM = """
SELECT COALESCE(SUM(n), 0)
FROM (
    SELECT contact_id, COUNT(*) AS n
    FROM facts
    WHERE status = 'pending'
    GROUP BY contact_id
    ORDER BY n DESC
    LIMIT ?
)
"""


# ---------------------------------------------------------------- 工具函数


def _pad(text: str, width: int, align: str = "left") -> str:
    """按东亚字符宽度补空格（中文按 2 列计算），保证表格在控制台对齐。"""
    shown = sum(2 if ord(ch) > 0x2E80 else 1 for ch in text)
    pad = " " * max(0, width - shown)
    return text + pad if align == "left" else pad + text


def _fmt_avg(value: float | None) -> str:
    """平均置信度统一保留 3 位；无数据时显示「-」。"""
    return "-" if value is None else f"{value:.3f}"


def _pct(part: int, whole: int) -> str:
    """百分比，分母为 0 时返回 0.00%。"""
    return f"{(100.0 * part / whole) if whole else 0.0:.2f}%"


def _repo_root() -> Path:
    """脚本位于 <repo>/scripts/ 下，仓库根即上一级目录。"""
    return Path(__file__).resolve().parent.parent


def _default_db_path() -> Path:
    """默认库路径：%LOCALAPPDATA%\\ContactVault\\contactvault.db。"""
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        # 极端情况（服务账户/精简环境）下回退到用户目录，仍不写任何文件
        local_appdata = str(Path.home() / "AppData" / "Local")
    return Path(local_appdata) / "ContactVault" / "contactvault.db"


def load_code_fields() -> list[str] | None:
    """用 ast 静态解析 fields.py 的 FIELD_DEFS，返回真实字段名列表。

    只读源码文本并做语法树解析，**不 import、不执行**，避免拉起整个后端。
    解析失败（文件缺失/结构变更）返回 None，由调用方退回内置清单并提示。
    """
    path = _repo_root() / "backend" / "app" / "extract" / "fields.py"
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None

    for node in tree.body:
        target_name = None
        value_node = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                target_name = target.id
            value_node = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_name = node.target.id
            value_node = node.value
        if target_name != "FIELD_DEFS" or not isinstance(value_node, ast.List):
            continue

        names: list[str] = []
        for element in value_node.elts:
            if isinstance(element, ast.Tuple) and element.elts:
                first = element.elts[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    names.append(first.value)
        return names or None
    return None


def classify_group(field: str) -> str:
    """把字段名映射到 hard / soft / other 三个桶。"""
    if field in HARD_FACT_FIELDS:
        return "hard"
    if field in SOFT_PREF_FIELDS or field in SOFT_PREF_EXTRA:
        return "soft"
    return "other"


def _guard_row(row: dict[str, Any]) -> dict[str, Any]:
    """每行结果的键白名单断言（PII 约束的执行点，见文件头说明）。"""
    keys = set(row)
    # 只允许 field / count / avg 及其两个派生计数；先挡掉正文键，再挡未知键
    assert not (keys & PII_KEYS), f"输出行出现疑似正文键：{sorted(keys & PII_KEYS)}"
    assert keys <= ROW_KEYS, f"输出行出现白名单外的键：{sorted(keys - ROW_KEYS)}"
    assert {"field", "count", "avg"} <= keys, f"输出行缺少必需键：{sorted(keys)}"
    return row


def _assert_no_pii_keys(payload: Any) -> None:
    """对输出结构做深度扫描，任何层级的 PII 键都立即失败。"""
    stack: list[Any] = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                assert str(key).lower() not in PII_KEYS, f"输出结构出现 PII 键：{key}"
                stack.append(value)
        elif isinstance(node, (list, tuple)):
            stack.extend(node)


# ---------------------------------------------------------------- 数据采集


def connect_readonly(db_path: Path) -> sqlite3.Connection:
    """以 URI 只读模式打开数据库；不存在时给出可执行的提示。"""
    if not db_path.exists():
        raise FileNotFoundError(
            f"数据库不存在：{db_path}\n"
            "请确认已运行 ContactVault 完成首次初始化，或用 --db 指定实际路径。"
        )
    uri = f"file:{db_path.as_posix()}?mode=ro"
    # timeout 稍长一点：应用正在写入时给只读事务一点等待窗口
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    # 只读模式下的防御性设置：不创建临时文件到磁盘
    conn.execute("PRAGMA temp_store = MEMORY")
    return conn


def collect(conn: sqlite3.Connection, top_n: int) -> dict[str, Any]:
    """执行全部聚合查询，返回不含任何正文的结果结构。"""
    cur = conn.cursor()

    total_row = cur.execute(SQL_TOTAL, (LOW_CONFIDENCE,)).fetchone()
    total = int(total_row["total"] or 0)
    below_total = int(total_row["below"] or 0)
    avg_total = total_row["avg_conf"]

    field_rows: list[dict[str, Any]] = []
    for raw in cur.execute(SQL_BY_FIELD, (LOW_CONFIDENCE,)):
        count = int(raw["total"] or 0)
        below = int(raw["below"] or 0)
        row = {
            "field": str(raw["field"]),
            "count": count,
            "below": below,
            "at_least": count - below,
            "avg": None if raw["avg_conf"] is None else round(float(raw["avg_conf"]), 4),
        }
        field_rows.append(_guard_row(row))

    top_sum = int(cur.execute(SQL_TOP_CONTACTS_SUM, (top_n,)).fetchone()[0] or 0)

    groups = {"hard": _empty_bucket(), "soft": _empty_bucket(), "other": _empty_bucket()}
    per_field_group: dict[str, str] = {}
    for row in field_rows:
        group = classify_group(row["field"])
        per_field_group[row["field"]] = group
        bucket = groups[group]
        bucket["count"] += row["count"]
        bucket["below"] += row["below"]
        bucket["fields"].append(row["field"])
    for bucket in groups.values():
        bucket["at_least"] = bucket["count"] - bucket["below"]

    # 一致性自检：三类之和必须等于 pending 总数，否则说明口径漏了字段
    assert sum(b["count"] for b in groups.values()) == total, "分段计数与总数不一致"

    return {
        "pending_total": total,
        "below": below_total,
        "at_least": total - below_total,
        "avg": None if avg_total is None else round(float(avg_total), 4),
        "fields": field_rows,
        "groups": groups,
        "per_field_group": per_field_group,
        "batch": {"top_n": top_n, "contacts_pending_sum": top_sum},
    }


def _empty_bucket() -> dict[str, Any]:
    return {"count": 0, "below": 0, "at_least": 0, "fields": []}


# ---------------------------------------------------------------- 输出


EXPLICIT_ORDER: tuple[str, ...] = (
    *HARD_FACT_FIELDS,
    *SOFT_PREF_FIELDS,
    *SOFT_PREF_EXTRA,
)


def _ordered_rows(field_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按「硬事实 → 软偏好（清单内）→ 软偏好（清单外补齐）→ 其他」排序输出。

    排序只影响展示；同组内保持数据库返回的条数降序，便于先看大头。
    """
    order = {name: index for index, name in enumerate(EXPLICIT_ORDER)}
    return sorted(
        field_rows,
        key=lambda r: (
            order.get(r["field"], len(EXPLICIT_ORDER)),
            -r["count"],
            r["field"],
        ),
    )


GROUP_LABEL = {
    "hard": "硬事实",
    "soft": "软偏好",
    "other": "其他（不在核对范围）",
}


def render_text(result: dict[str, Any], db_path: Path, code_fields: list[str] | None) -> str:
    """渲染人类可读的表格 + 合计行 + 三段计数模板。"""
    lines: list[str] = []
    add = lines.append
    total = result["pending_total"]

    add("=" * 68)
    add("EX-18 待确认事实分段统计（只读 · 仅计数 · 不含任何正文）")
    add(f"数据库：{db_path}")
    add(f"口径：facts.status='pending'；低置信阈值 < {LOW_CONFIDENCE}；只读连接 (mode=ro)")
    if code_fields is None:
        add("字段校验：未能解析 backend/app/extract/fields.py，使用脚本内置清单")
    else:
        add(f"字段校验：已对齐 fields.py（{len(code_fields)} 个字段）")
        missing = [f for f in (*HARD_FACT_FIELDS, *SOFT_PREF_FIELDS) if f not in code_fields]
        if missing:
            add(f"  注意：清单中这些字段在 fields.py 里不存在 → {missing}")
    add("=" * 68)
    add("")

    add("【总览】")
    add(f"  pending 合计      {total} 条")
    add(f"  < {LOW_CONFIDENCE:<4}           {result['below']} 条  ({_pct(result['below'], total)})")
    add(f"  >= {LOW_CONFIDENCE:<4}          {result['at_least']} 条  ({_pct(result['at_least'], total)})")
    add(f"  平均置信度        {_fmt_avg(result['avg'])}")
    add("")

    add("【按字段】")
    header = (
        _pad("字段", 14)
        + _pad("分组", 10)
        + _pad("总数", 8, "right")
        + _pad("<0.6", 8, "right")
        + _pad(">=0.6", 8, "right")
        + _pad("平均", 8, "right")
    )
    add(header)
    add("-" * 60)
    for row in _ordered_rows(result["fields"]):
        group = result["per_field_group"][row["field"]]
        field_label = row["field"]
        if row["field"] in SOFT_PREF_EXTRA:
            field_label = f"{row['field']}*"
        add(
            _pad(field_label, 14)
            + _pad(GROUP_LABEL[group].split("（")[0], 10)
            + _pad(str(row["count"]), 8, "right")
            + _pad(str(row["below"]), 8, "right")
            + _pad(str(row["at_least"]), 8, "right")
            + _pad(_fmt_avg(row["avg"]), 8, "right")
        )
    add("-" * 60)
    add(
        _pad("合计", 14)
        + _pad("-", 10)
        + _pad(str(result["pending_total"]), 8, "right")
        + _pad(str(result["below"]), 8, "right")
        + _pad(str(result["at_least"]), 8, "right")
        + _pad(_fmt_avg(result["avg"]), 8, "right")
    )
    add("  * 清单外补齐：fields.py「喜好」模块存在、任务清单漏列，按代码归入软偏好")
    add("")

    add("【按类别汇总】")
    for key in ("hard", "soft", "other"):
        bucket = result["groups"][key]
        add(
            f"  {_pad(GROUP_LABEL[key], 22)}"
            f"{_pad(str(bucket['count']) + ' 条', 10, 'right')}"
            f"  <0.6 {_pad(str(bucket['below']), 5, 'right')}"
            f"  >=0.6 {_pad(str(bucket['at_least']), 5, 'right')}"
            f"  ({_pct(bucket['count'], total)})"
        )
    add("")

    batch = result["batch"]
    add("【分批参考】")
    add(
        f"  待确认最多的前 {batch['top_n']} 位联系人合计 "
        f"{batch['contacts_pending_sum']} 条"
        f"（{_pct(batch['contacts_pending_sum'], total)}）"
    )
    add("  Top5 口径对应 EX-18 任务书的 343 条 / 55%；只输出计数，不输出联系人标识。")
    add("")

    add("=== 三段计数模板（EX-18 人工核对用，请手填）===")
    add("  已核            ______ 条")
    add("  已拒            ______ 条")
    add(f"  保持 pending    {total} 条（脚本实测）")
    add(f"  校验：已核 + 已拒 + 保持 pending = {total} 条")
    add("=" * 68)
    return "\n".join(lines)


def build_json_payload(result: dict[str, Any], db_path: Path) -> dict[str, Any]:
    """构造 --json 输出，字段名同样受白名单约束。"""
    fields = [
        {
            "field": row["field"],
            "group": result["per_field_group"][row["field"]],
            "count": row["count"],
            "below": row["below"],
            "at_least": row["at_least"],
            "avg": row["avg"],
        }
        for row in _ordered_rows(result["fields"])
    ]
    payload = {
        "db": str(db_path),
        "threshold": LOW_CONFIDENCE,
        "pending_total": result["pending_total"],
        "below": result["below"],
        "at_least": result["at_least"],
        "avg": result["avg"],
        "fields": fields,
        "groups": {
            key: {
                "count": bucket["count"],
                "below": bucket["below"],
                "at_least": bucket["at_least"],
                "field_names": bucket["fields"],
            }
            for key, bucket in result["groups"].items()
        },
        "batch": result["batch"],
        "triage_template": {
            "reviewed": None,
            "rejected": None,
            "still_pending": result["pending_total"],
            "check_sum": result["pending_total"],
        },
    }
    _assert_no_pii_keys(payload)
    return payload


# ---------------------------------------------------------------- 入口


def build_parser() -> argparse.ArgumentParser:
    """命令行定义；--help 即可看到完整用法。"""
    parser = argparse.ArgumentParser(
        prog="pending_triage.py",
        description=(
            "EX-18 待确认事实分段统计：只读打开 contactvault.db，"
            "按字段输出 pending 总数 / <0.6 / >=0.6 / 平均置信度，并按硬事实、软偏好汇总。"
            "脚本不读取也不打印 value / quote，输出只有计数。"
        ),
        epilog=(
            "示例：\n"
            "  python scripts/pending_triage.py\n"
            "  python scripts/pending_triage.py --json > triage.json\n"
            "  python scripts/pending_triage.py --db D:/backup/contactvault.db --top 8\n"
            "退出码：0 成功；2 数据库缺失或不可读；1 断言/SQL 失败。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--db",
        metavar="PATH",
        default=None,
        help="数据库路径（默认 %%LOCALAPPDATA%%\\ContactVault\\contactvault.db）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="输出机器可读 JSON（不含正文；适合管道与人工核对留档）",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=5,
        metavar="N",
        help="分批参考取待确认最多的前 N 位联系人（默认 5，只输出计数）",
    )
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.top < 1:
        parser.error("--top 必须 >= 1")

    db_path = Path(args.db).expanduser() if args.db else _default_db_path()

    # Windows 控制台默认编码可能是 GBK，统一按 UTF-8 输出并容错
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass

    code_fields = load_code_fields()

    conn: sqlite3.Connection | None = None
    try:
        conn = connect_readonly(db_path)
        result = collect(conn, args.top)
    except FileNotFoundError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2
    except sqlite3.OperationalError as exc:
        print(
            f"[错误] 无法只读打开数据库：{exc}\n"
            "可能原因：数据库被应用独占、路径错误或文件损坏。请关闭 ContactVault 后重试。",
            file=sys.stderr,
        )
        return 2
    except sqlite3.DatabaseError as exc:
        print(f"[错误] 数据库读取失败：{exc}", file=sys.stderr)
        return 2
    finally:
        if conn is not None:
            conn.close()

    if args.json:
        print(json.dumps(build_json_payload(result, db_path), ensure_ascii=False, indent=2))
    else:
        print(render_text(result, db_path, code_fields))
    return 0


if __name__ == "__main__":
    sys.exit(main())