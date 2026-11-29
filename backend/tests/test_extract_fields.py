"""字段词典的模块归属与 TTL 规则。

这些函数被画像分组、过期清理、提示词生成三条链路共用，
一旦映射错位，事实会被放进错误的详情页分组或提前过期。
"""

import pytest

from app.extract import fields as fmeta


def test_active_threshold_is_the_documented_boundary():
    assert fmeta.ACTIVE_THRESHOLD == 0.7


@pytest.mark.parametrize("name,module,_vol,_ttl,_hint", fmeta.FIELD_DEFS)
def test_module_of_known_field_matches_definition(name, module, _vol, _ttl, _hint):
    assert fmeta.module_of(name) == module


@pytest.mark.parametrize(
    "field,expected",
    [("爱好", "喜好"), ("其他备注", "生活状况"), ("不存在的字段", "其他"), ("", "其他")],
)
def test_module_of_legacy_and_unknown_fields(field, expected):
    assert fmeta.module_of(field) == expected


@pytest.mark.parametrize(
    "field,expected",
    [
        ("健康状况", 30),
        ("送礼线索", 120),
        ("正在忙的事", 14),
        ("近期计划", 60),
        ("生活状况", 365),
    ],
)
def test_ttl_of_ephemeral_fields(field, expected):
    assert fmeta.ttl_of(field) == expected


@pytest.mark.parametrize("field", ["生日", "家乡", "职业", "感官偏好", "过敏"])
def test_ttl_of_stable_and_evolving_fields_is_none(field):
    assert fmeta.ttl_of(field) is None


@pytest.mark.parametrize("field", ["爱好", "其他备注", "从未见过的字段"])
def test_ttl_of_legacy_or_unknown_field_is_none(field):
    assert fmeta.ttl_of(field) is None


def test_every_defined_field_belongs_to_a_known_module():
    used = {meta["module"] for meta in fmeta.FIELD_META.values()}
    assert used <= set(fmeta.MODULE_ORDER)


def test_prompt_fields_covers_every_module_and_field():
    prompt = fmeta.prompt_fields()
    for module in fmeta.MODULE_ORDER:
        assert f"{module}：" in prompt
    for name in fmeta.FIELDS:
        assert name in prompt
    # 分组之间用「；」连接，模块数量决定了分隔符数量
    assert prompt.count("；") == len(fmeta.MODULE_ORDER) - 1


def test_field_hints_contains_every_field_with_its_hint():
    hints = fmeta.field_hints()
    for name, meta in fmeta.FIELD_META.items():
        assert f"{name}（{meta['hint']}）" in hints


def test_fields_list_preserves_definition_order():
    assert fmeta.FIELDS == [row[0] for row in fmeta.FIELD_DEFS]
    assert fmeta.FIELDS[:2] == ["称呼偏好", "生日"]