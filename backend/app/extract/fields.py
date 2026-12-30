"""抽取字段词典。

字段分两层：大模块（module）→ 字段（field）。模块决定详情页的展示分组，
字段的 volatility 决定同一字段出现矛盾值时怎么取舍、以及事实多久过期。

volatility 取值：
- stable   基本不变（生日、家乡、过敏），不过期
- evolving 会变但是长期有效（城市、职业、喜好），取最新一条
- ephemeral 短期状态（正在忙、健康、计划），带有效期，过期自动从画像里隐去
"""

from __future__ import annotations

ACTIVE_THRESHOLD = 0.7

# (field, module, volatility, ttl_days, hint)
# ttl_days 只在 ephemeral 上有意义，None 表示不过期。
FIELD_DEFS: list[tuple[str, str, str, int | None, str]] = [
    # 基本档案
    ("称呼偏好", "基本档案", "stable", None, "对方希望你怎么称呼，或他自称什么"),
    ("生日", "基本档案", "stable", None, "阳历/农历都要注明，如「3月26日」"),
    ("家乡", "基本档案", "stable", None, "籍贯或老家，如「福建」「赣州」"),
    ("所在城市", "基本档案", "evolving", None, "当前生活/工作城市，如「样例城市甲」"),
    ("职业", "基本档案", "evolving", None, "如「大学生」「包工头」「实习生」"),
    ("公司", "基本档案", "evolving", None, "公司或学校全称"),
    ("职位", "基本档案", "evolving", None, "岗位名称，如「后台开发」「体育部副部长」"),
    # 喜好（七类，各自独立成组）
    ("感官偏好", "喜好", "evolving", None, "视觉、听觉、味觉、触觉、嗅觉上的偏好，如「爱吃辣」「讨厌烟味」"),
    ("审美偏好", "喜好", "evolving", None, "对美感、风格、形式、色彩的偏好，如「喜欢极简风」「偏爱暗色」"),
    ("物质偏好", "喜好", "evolving", None, "对具体物品、品牌、数码、服饰的偏好，如「买鞋只买AJ」"),
    ("社交偏好", "喜好", "evolving", None, "对人际交往、相处方式、社交环境的偏好，如「不喜欢人多」"),
    ("知识偏好", "喜好", "evolving", None, "对学科、信息、学习与探索的偏好，如「喜欢看历史」"),
    ("活动偏好", "喜好", "evolving", None, "运动、旅行、游戏、娱乐、休闲类偏好，如「玩英雄联盟」「爬山」"),
    ("价值偏好", "喜好", "evolving", None, "对自由、稳定、秩序、竞争、责任等的取向，如「不想结婚生子」"),
    # 家庭
    ("家庭成员", "家庭", "evolving", None, "如「有弟弟」「妈妈在福州」"),
    ("宠物", "家庭", "evolving", None, "宠物种类与名字"),
    # 身体与习惯
    ("健康状况", "身体与习惯", "ephemeral", 30, "当前身体状况，如「感冒发烧」；不要写成性格评价"),
    ("过敏", "身体与习惯", "stable", None, "食物或环境过敏源，如「紫外线过敏」"),
    ("饮食忌口", "身体与习惯", "evolving", None, "不吃什么、不吃辣、忌酒等"),
    # 相处
    ("忌讳话题", "相处", "evolving", None, "不愿被提起的话题，如「别提加班」"),
    ("送礼线索", "相处", "ephemeral", 120, "想要的、缺的东西，或明确的礼物线索"),
    # 近况
    ("正在忙的事", "近况", "ephemeral", 14, "近期正在做的事，如「准备科目三」"),
    ("近期计划", "近况", "ephemeral", 60, "明确说出口的安排，如「下周去重庆」"),
    # 生活状况
    ("生活状况", "生活状况", "evolving", 365, "住房、车、收入水平等背景，如「租房240一月」「有车」"),
]

MODULE_ORDER = ["基本档案", "喜好", "家庭", "身体与习惯", "相处", "近况", "生活状况"]

FIELDS = [name for name, *_ in FIELD_DEFS]

FIELD_META: dict[str, dict] = {
    name: {"field": name, "module": module, "volatility": vol, "ttl_days": ttl, "hint": hint}
    for name, module, vol, ttl, hint in FIELD_DEFS
}

# 旧版字段：不再参与抽取，历史数据仍可展示
LEGACY_FIELDS = {
    "爱好": "喜好",
    "其他备注": "生活状况",
}

SOFT_PREFERENCE_MODULES = ("喜好", "生活状况")
SOFT_PREFERENCE_FIELDS = frozenset(
    name for name, module, *_ in FIELD_DEFS if module in SOFT_PREFERENCE_MODULES
)
EXTRACT_MODES = ("facts_only", "full")


def is_soft_field(field: str) -> bool:
    return field in SOFT_PREFERENCE_FIELDS


def active_fields(include_soft: bool = True) -> list[str]:
    if include_soft:
        return list(FIELDS)
    return [name for name in FIELDS if name not in SOFT_PREFERENCE_FIELDS]


def module_of(field: str) -> str:
    if field in FIELD_META:
        return FIELD_META[field]["module"]
    return LEGACY_FIELDS.get(field, "其他")


def ttl_of(field: str) -> int | None:
    return FIELD_META.get(field, {}).get("ttl_days")


def prompt_fields(include_soft: bool = True) -> str:
    """给模型的字段清单，按模块分组，便于它先归类再落字段。"""
    lines: list[str] = []
    for module in MODULE_ORDER:
        if not include_soft and module in SOFT_PREFERENCE_MODULES:
            continue
        names = [name for name, m, *_ in FIELD_DEFS if m == module]
        lines.append(f"{module}：{'、'.join(names)}")
    return "；".join(lines)


def field_hints(include_soft: bool = True) -> str:
    return "；".join(
        f"{name}（{meta['hint']}）"
        for name, meta in FIELD_META.items()
        if include_soft or name not in SOFT_PREFERENCE_FIELDS
    )