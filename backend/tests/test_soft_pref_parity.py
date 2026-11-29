"""软偏好字段清单一致性守护：前端展示判定 vs 后端真实字段集合。

漂移后果：前端少一个字段 → 该字段的 pending 候选不打「旧单句结果 / 不可用于简报」
标注，用户会误以为可直接采信。故用一条测试把两侧钉死。
"""

from __future__ import annotations

import re
from pathlib import Path

from app.extract.fields import FIELD_DEFS

REPO_ROOT = Path(__file__).resolve().parents[2]
CONST_TS = REPO_ROOT / "frontend" / "src" / "constants.ts"
# 软偏好 = module 为「喜好」或「生活状况」的字段；不要用 evolving+ttl None，
# 否则会把「饮食忌口」「忌讳话题」这类约束字段也吸进来。
SOFT_MODULES = ("喜好", "生活状况")


def _frontend_fields() -> set[str]:
    text = CONST_TS.read_text(encoding="utf-8")
    marker = "export const SOFT_PREFERENCE_FIELDS = ["
    assert marker in text, "constants.ts 结构变了，请同步本测试"
    block = text.split(marker, 1)[1].split("] as const", 1)[0]
    return set(re.findall(r'"([^"]+)"', block))


def _backend_fields() -> dict[str, str]:
    return {name: vol for name, module, vol, *_ in FIELD_DEFS if module in SOFT_MODULES}


def test_frontend_soft_pref_fields_equal_backend_modules():
    be = _backend_fields()
    fe = _frontend_fields()
    assert fe == set(be), f"仅前端={sorted(fe - set(be))}，仅后端={sorted(set(be) - fe)}"
    assert len(be) == 8, f"软偏好应为 8 个，实际 {len(be)}：{sorted(be)}"


def test_soft_pref_fields_are_all_evolving():
    for name, vol in _backend_fields().items():
        assert vol == "evolving", f"{name} 的 volatility 变为 {vol}，前端标注口径需重新定义"