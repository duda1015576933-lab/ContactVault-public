"""relations.py 的质量档位与天数计算，重点锁定四套阈值。

quality_level 的阈值直接决定画像卡片上的「较新/较近/较旧」标签，
每一档的边界（等于阈值 / 超过 1 天）都必须精确：
- family：90 / 365 / 730
- friend、other：90 / 180 / 365
- colleague、client：30 / 90 / 365
超出最后一档返回 old（该分支此前从未被执行）。
"""

from datetime import date, timedelta

import pytest

from app import relations


@pytest.mark.parametrize(
    "age,expected",
    [
        (89, "fresh"),
        (90, "fresh"),
        (91, "recent"),
        (364, "recent"),
        (365, "recent"),
        (366, "stale"),
        (729, "stale"),
        (730, "stale"),
        (731, "old"),
    ],
)
def test_family_thresholds(age, expected):
    assert relations.quality_level("family", age) == expected


@pytest.mark.parametrize(
    "age,expected",
    [
        (89, "fresh"),
        (90, "fresh"),
        (91, "recent"),
        (179, "recent"),
        (180, "recent"),
        (181, "stale"),
        (364, "stale"),
        (365, "stale"),
        (366, "old"),
    ],
)
def test_friend_thresholds(age, expected):
    assert relations.quality_level("friend", age) == expected


@pytest.mark.parametrize("relation", ["colleague", "client"])
@pytest.mark.parametrize(
    "age,expected",
    [
        (29, "fresh"),
        (30, "fresh"),
        (31, "recent"),
        (89, "recent"),
        (90, "recent"),
        (91, "stale"),
        (364, "stale"),
        (365, "stale"),
        (366, "old"),
    ],
)
def test_colleague_and_client_thresholds(relation, age, expected):
    assert relations.quality_level(relation, age) == expected


@pytest.mark.parametrize("relation", ["other", None, "unknown-relation"])
@pytest.mark.parametrize(
    "age,expected",
    [
        (89, "fresh"),
        (90, "fresh"),
        (91, "recent"),
        (179, "recent"),
        (180, "recent"),
        (181, "stale"),
        (364, "stale"),
        (365, "stale"),
        (366, "old"),
    ],
)
def test_other_relations_fall_back_to_friend_thresholds(relation, age, expected):
    assert relations.quality_level(relation, age) == expected


@pytest.mark.parametrize(
    "relation", ["family", "friend", "colleague", "client", "other", None]
)
def test_missing_age_returns_none(relation):
    assert relations.quality_level(relation, None) is None


@pytest.mark.parametrize("relation", ["family", "friend", "colleague", "client", "other"])
def test_future_date_counts_as_fresh(relation):
    assert relations.quality_level(relation, -1) == "fresh"


@pytest.mark.parametrize("age", [732, 3650, 100000])
def test_far_beyond_stale_threshold_is_old(age):
    assert relations.quality_level("family", age) == "old"


def test_stale_boundary_differs_between_family_and_friend():
    # 400 天对家人仍是 stale，对朋友已经 old —— 防止阈值被抄错成同一套
    assert relations.quality_level("family", 400) == "stale"
    assert relations.quality_level("friend", 400) == "old"
    # 60 天对同事已过 fresh，对家人仍是 fresh
    assert relations.quality_level("colleague", 60) == "recent"
    assert relations.quality_level("family", 60) == "fresh"


# ------------------------------------------------------------------ days_since


def test_days_since_none_and_empty_return_none():
    assert relations.days_since(None) is None
    assert relations.days_since("") is None


@pytest.mark.parametrize("raw", ["abc", "2024-13-01", "2024-02-30", "not-a-date"])
def test_days_since_malformed_dates_return_none(raw):
    assert relations.days_since(raw) is None


def test_days_since_today_is_zero():
    today = date(2024, 6, 15)
    assert relations.days_since("2024-06-15", today) == 0


def test_days_since_counts_backwards():
    today = date(2024, 6, 15)
    assert relations.days_since("2024-06-10", today) == 5
    assert relations.days_since("2023-06-15", today) == 366


def test_days_since_future_date_is_negative():
    today = date(2024, 6, 15)
    assert relations.days_since("2024-06-20", today) == -5
    assert relations.days_since("2024-07-15", today) == -30


def test_days_since_uses_only_the_date_part():
    today = date(2024, 6, 15)
    assert relations.days_since("2024-06-10T23:59:59", today) == 5
    assert relations.days_since("2024-06-15T00:00:00", today) == 0


def test_days_since_defaults_to_real_today():
    expected = (date.today() - date(2024, 1, 1)).days
    assert relations.days_since("2024-01-01") == expected


# ------------------------------------------------ 其余映射函数的兜底分支（保证全文件覆盖）


@pytest.mark.parametrize("relation", ["family", "friend", "colleague", "client", "other"])
def test_relation_helpers_return_relation_specific_values(relation):
    assert relations.label(relation) == relations.RELATION_LABELS[relation]
    assert relations.window_days(relation) == relations.WINDOW_DAYS[relation]
    assert relations.empty_text(relation) == relations.EMPTY_TEXT[relation]
    assert relations.moment_fields(relation) == relations.MOMENT_FIELDS[relation]
    assert relations.caution_fields(relation) == relations.CAUTION_FIELDS[relation]
    assert relations.required_fields(relation) == relations.REQUIRED_FIELDS[relation]


@pytest.mark.parametrize("relation", [None, "unknown-relation", ""])
def test_relation_helpers_fall_back_to_default(relation):
    assert relations.label(relation) == "其他"
    assert relations.window_days(relation) == relations.WINDOW_DAYS["other"]
    assert relations.empty_text(relation) == relations.EMPTY_TEXT["other"]
    assert relations.moment_fields(relation) == relations.MOMENT_FIELDS["other"]
    assert relations.caution_fields(relation) == relations.CAUTION_FIELDS["other"]
    assert relations.required_fields(relation) == relations.REQUIRED_FIELDS["other"]


def test_window_days_matches_quality_thresholds():
    assert relations.window_days("family") == 365
    assert relations.window_days("friend") == 180
    assert relations.window_days("colleague") == relations.window_days("client") == 90


def test_quality_labels_cover_every_level():
    for level in ("fresh", "recent", "stale", "old"):
        assert relations.QUALITY_LABELS[level]