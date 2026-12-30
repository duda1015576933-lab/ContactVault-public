from __future__ import annotations

from datetime import date, datetime

RELATIONS = ("family", "friend", "colleague", "client", "other")
DEFAULT_RELATION = "other"
RELATION_LABELS = {
    "family": "家人",
    "friend": "朋友",
    "colleague": "同事",
    "client": "客户",
    "other": "其他",
}

WINDOW_DAYS = {
    "family": 365,
    "friend": 180,
    "colleague": 90,
    "client": 90,
    "other": 180,
}

DEFAULT_CYCLES: dict[str, int] = {
    "family": 30,
    "client": 30,
    "friend": 60,
    "colleague": 90,
}

EMPTY_TEXT = {
    "family": "最近一年没有新动态",
    "friend": "最近半年没有新动态",
    "colleague": "最近三个月没有新动态",
    "client": "最近三个月没有新动态",
    "other": "最近半年没有新动态",
}

MOMENT_FIELDS = {
    "family": ["健康状况", "家庭成员", "近期计划", "生活状况", "生日"],
    "friend": ["活动偏好", "正在忙的事", "近期计划", "生活状况", "所在城市"],
    "colleague": ["职业", "职位", "公司", "所在城市", "近期计划"],
    "client": ["公司", "职位", "所在城市", "近期计划", "送礼线索"],
    "other": ["正在忙的事", "生活状况", "职业", "所在城市", "活动偏好"],
}

CAUTION_FIELDS = {
    "family": ["过敏", "饮食忌口", "忌讳话题", "称呼偏好"],
    "friend": ["饮食忌口", "过敏", "忌讳话题", "称呼偏好"],
    "colleague": ["忌讳话题", "称呼偏好", "送礼线索"],
    "client": ["忌讳话题", "称呼偏好", "饮食忌口"],
    "other": ["忌讳话题", "过敏", "饮食忌口", "称呼偏好"],
}

REQUIRED_FIELDS = {
    "family": ["健康状况", "家庭成员", "近期计划", "生活状况", "生日"],
    "friend": ["活动偏好", "正在忙的事", "近期计划", "所在城市", "饮食忌口"],
    "colleague": ["职业", "职位", "公司", "所在城市", "近期计划"],
    "client": ["公司", "职位", "所在城市", "近期计划", "送礼线索"],
    "other": ["正在忙的事", "生活状况", "职业", "所在城市", "活动偏好"],
}

QUALITY_LABELS = {
    "fresh": "画像较新",
    "recent": "画像较近",
    "stale": "画像较旧",
    "old": "画像较旧",
}


def label(relation: str | None) -> str:
    return RELATION_LABELS.get(relation or DEFAULT_RELATION, RELATION_LABELS[DEFAULT_RELATION])


def window_days(relation: str | None) -> int:
    return WINDOW_DAYS.get(relation or DEFAULT_RELATION, WINDOW_DAYS[DEFAULT_RELATION])


def empty_text(relation: str | None) -> str:
    return EMPTY_TEXT.get(relation or DEFAULT_RELATION, EMPTY_TEXT[DEFAULT_RELATION])


def moment_fields(relation: str | None) -> list[str]:
    return MOMENT_FIELDS.get(relation or DEFAULT_RELATION, MOMENT_FIELDS[DEFAULT_RELATION])


def caution_fields(relation: str | None) -> list[str]:
    return CAUTION_FIELDS.get(relation or DEFAULT_RELATION, CAUTION_FIELDS[DEFAULT_RELATION])


def required_fields(relation: str | None) -> list[str]:
    return REQUIRED_FIELDS.get(relation or DEFAULT_RELATION, REQUIRED_FIELDS[DEFAULT_RELATION])


def quality_level(relation: str | None, age_days: int | None) -> str | None:
    if age_days is None:
        return None
    if relation == "family":
        fresh, recent, stale = 90, 365, 730
    elif relation in ("colleague", "client"):
        fresh, recent, stale = 30, 90, 365
    else:
        fresh, recent, stale = 90, 180, 365
    if age_days <= fresh:
        return "fresh"
    if age_days <= recent:
        return "recent"
    if age_days <= stale:
        return "stale"
    return "old"


def days_since(ts: str | None, today: date | None = None) -> int | None:
    if not ts:
        return None
    try:
        return ((today or date.today()) - datetime.fromisoformat(ts[:10]).date()).days
    except ValueError:
        return None