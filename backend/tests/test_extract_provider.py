"""模型输出解析：模型会返回各种畸形 JSON，解析层必须要么修复、要么明确报错。

覆盖 parse_items / parse_keep 的全部容错分支，以及 provider 的错误映射与重试。
"""

import json

import httpx
import pytest

from app.extract import provider as p


class FakeResponse:
    def __init__(self, status_code=200, payload=None, *, raw_json_error=False):
        self.status_code = status_code
        self._payload = payload
        self._raw_json_error = raw_json_error

    def json(self):
        if self._raw_json_error:
            raise ValueError("not json")
        return self._payload


# ---------------------------------------------------------------- parse_items


def test_parse_items_reads_plain_object():
    raw = json.dumps({"items": [{"field": "职业", "value": "学生", "quote": "我是学生"}]})
    items = p.parse_items(raw)
    assert items == [{"field": "职业", "value": "学生", "quote": "我是学生"}]


def test_parse_items_strips_json_code_fence():
    raw = '```json\n{"items": [{"field": "宠物", "value": "猫"}]}\n```'
    assert p.parse_items(raw) == [{"field": "宠物", "value": "猫"}]


def test_parse_items_ignores_explanation_around_object():
    raw = '好的，结果如下：\n{"items": [{"field": "家乡", "value": "福建"}]}\n希望有帮助。'
    assert p.parse_items(raw) == [{"field": "家乡", "value": "福建"}]


def test_parse_items_repairs_trailing_commas():
    raw = '{"items": [{"field": "职业", "value": "学生",},],}'
    assert p.parse_items(raw) == [{"field": "职业", "value": "学生"}]


def test_parse_items_accepts_bare_array_and_drops_non_dicts():
    raw = '[{"field": "职业", "value": "学生"}, "噪音", 42, null]'
    assert p.parse_items(raw) == [{"field": "职业", "value": "学生"}]


def test_parse_items_wraps_single_item_object():
    raw = '{"field": "生日", "value": "3月26日", "quote": "我3月26日生日"}'
    assert p.parse_items(raw) == [
        {"field": "生日", "value": "3月26日", "quote": "我3月26日生日"}
    ]


@pytest.mark.parametrize("key", ["items", "facts", "data", "content", "result", "list", "数组"])
def test_parse_items_accepts_each_documented_list_key(key):
    raw = json.dumps({key: [{"field": "职业", "value": "学生"}]})
    assert p.parse_items(raw) == [{"field": "职业", "value": "学生"}]


def test_parse_items_falls_back_to_first_list_value():
    raw = '{"count": 1, "records": [{"field": "职业", "value": "学生"}]}'
    assert p.parse_items(raw) == [{"field": "职业", "value": "学生"}]


def test_parse_items_raises_when_object_has_no_list():
    with pytest.raises(p.ExtractionError, match="期望 items 数组"):
        p.parse_items('{"count": 1, "note": "not a list"}')


def test_parse_items_raises_on_scalar_json():
    with pytest.raises(p.ExtractionError, match="期望 JSON 数组"):
        p.parse_items("123")


def test_parse_items_raises_on_garbage():
    with pytest.raises(p.ExtractionError, match="不是合法 JSON"):
        p.parse_items("模型今天不想说话")


def test_parse_items_raises_on_truncated_array():
    with pytest.raises(p.ExtractionError):
        p.parse_items('[{"field": "职业", "value": "学生"')


def test_parse_items_handles_bom_and_whitespace():
    raw = '\ufeff  [{"field": "职业", "value": "学生"}]  '
    assert p.parse_items(raw) == [{"field": "职业", "value": "学生"}]


# ----------------------------------------------------------------- parse_keep


def test_parse_keep_returns_int_set():
    assert p.parse_keep('{"keep": [1, 2]}') == {1, 2}


def test_parse_keep_handles_fence_comments_and_trailing_comma():
    raw = '```json\n{"keep": [2, 3,],}\n```'
    assert p.parse_keep(raw) == {2, 3}


@pytest.mark.parametrize(
    "entries,expected",
    [
        ([1, 2, 3], {1, 2, 3}),
        (["1", "2"], {1, 2}),
        (["+2"], set()),
        ([-3], {-3}),
        ([4.7], set()),
        ([None], set()),
        (["编号 1"], set()),
    ],
)
def test_parse_keep_filters_non_integer_entries(entries, expected):
    assert p.parse_keep(json.dumps({"keep": entries})) == expected


def test_parse_keep_ignores_extra_keys():
    assert p.parse_keep('{"keep": [1], "reason": "ok"}') == {1}


@pytest.mark.parametrize(
    "raw",
    ['{"keep": "1,2"}', '{"verdict": [1]}', "[1, 2]", '"keep"'],
)
def test_parse_keep_rejects_wrong_shape(raw):
    with pytest.raises(p.ExtractionError, match="复核结果不是合法 JSON"):
        p.parse_keep(raw)


def test_parse_keep_raises_on_broken_json():
    with pytest.raises(json.JSONDecodeError):
        p.parse_keep('{"keep": [1,')


# --------------------------------------------------------- _post_with_retry


def test_post_with_retry_gives_up_after_three_server_errors(monkeypatch):
    calls = []
    monkeypatch.setattr(p.time, "sleep", lambda _seconds: None)

    def fake_post(url, **kwargs):
        calls.append(url)
        return FakeResponse(503)

    monkeypatch.setattr(p.httpx, "post", fake_post)
    resp = p._post_with_retry("http://x/api", json={})
    assert resp.status_code == 503
    assert len(calls) == 3


def test_post_with_retry_stops_retrying_once_recovered(monkeypatch):
    statuses = iter([500, 429, 200])
    calls = []
    monkeypatch.setattr(p.time, "sleep", lambda _seconds: None)

    def fake_post(url, **kwargs):
        code = next(statuses)
        calls.append(code)
        return FakeResponse(code, {"ok": True})

    monkeypatch.setattr(p.httpx, "post", fake_post)
    assert p._post_with_retry("http://x/api").status_code == 200
    assert calls == [500, 429, 200]


def test_post_with_retry_does_not_retry_4xx(monkeypatch):
    calls = []
    monkeypatch.setattr(p.httpx, "post", lambda url, **k: (calls.append(url), FakeResponse(401))[1])
    assert p._post_with_retry("http://x/api").status_code == 401
    assert len(calls) == 1


def test_post_with_retry_reraises_timeout_immediately(monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append(url)
        raise httpx.TimeoutException("slow")

    monkeypatch.setattr(p.httpx, "post", fake_post)
    with pytest.raises(httpx.TimeoutException):
        p._post_with_retry("http://x/api")
    assert len(calls) == 1


def test_post_with_retry_retries_connection_error_then_raises_original(monkeypatch):
    calls = []
    monkeypatch.setattr(p.time, "sleep", lambda _seconds: None)

    def fake_post(url, **kwargs):
        calls.append(url)
        raise ConnectError("refused")

    monkeypatch.setattr(p.httpx, "post", fake_post)
    with pytest.raises(ConnectError):
        p._post_with_retry("http://x/api")
    assert len(calls) == 3


class ConnectError(Exception):
    """构造一个非 Timeout 的传输层异常，模拟连接被拒。"""


# -------------------------------------------------------- CloudProvider.complete


def _cloud():
    return p.CloudProvider("http://cloud/v1", "model-x", "sk-test")


def test_cloud_complete_returns_first_choice_content(monkeypatch):
    monkeypatch.setattr(
        p,
        "_post_with_retry",
        lambda *a, **k: FakeResponse(200, {"choices": [{"message": {"content": "{}"}}]}),
    )
    assert _cloud().complete("sys", "user") == "{}"


@pytest.mark.parametrize(
    "status,match",
    [
        (401, "Key 无效"),
        (403, "Key 无效"),
        (429, "限流"),
        (404, "接口地址或模型"),
        (500, "HTTP 500"),
    ],
)
def test_cloud_complete_maps_http_errors(monkeypatch, status, match):
    monkeypatch.setattr(p, "_post_with_retry", lambda *a, **k: FakeResponse(status))
    with pytest.raises(p.ExtractionError, match=match):
        _cloud().complete("sys", "user")


def test_cloud_complete_rejects_non_json_body(monkeypatch):
    monkeypatch.setattr(
        p, "_post_with_retry", lambda *a, **k: FakeResponse(200, raw_json_error=True)
    )
    with pytest.raises(p.ExtractionError, match="不是 JSON"):
        _cloud().complete("sys", "user")


def test_cloud_complete_rejects_missing_choices(monkeypatch):
    monkeypatch.setattr(p, "_post_with_retry", lambda *a, **k: FakeResponse(200, {"choices": []}))
    with pytest.raises(p.ExtractionError, match="没有 choices"):
        _cloud().complete("sys", "user")


def test_cloud_complete_wraps_transport_error(monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("network down")

    monkeypatch.setattr(p, "_post_with_retry", boom)
    with pytest.raises(p.ExtractionError, match="连不上云端模型服务"):
        _cloud().complete("sys", "user")


def test_cloud_complete_missing_content_returns_empty(monkeypatch):
    monkeypatch.setattr(
        p, "_post_with_retry", lambda *a, **k: FakeResponse(200, {"choices": [{}]})
    )
    assert _cloud().complete("sys", "user") == ""


# ------------------------------------------------------- OllamaProvider.complete


def _ollama():
    return p.OllamaProvider("http://127.0.0.1:11434/", "qwen2.5:7b")


def test_ollama_complete_strips_trailing_slash_and_reads_message(monkeypatch):
    monkeypatch.setattr(
        p,
        "_post_with_retry",
        lambda *a, **k: FakeResponse(200, {"message": {"content": '{"items": []}'}}),
    )
    prov = _ollama()
    assert prov.base_url == "http://127.0.0.1:11434"
    assert prov.complete("sys", "user") == '{"items": []}'


def test_ollama_complete_reports_missing_model(monkeypatch):
    monkeypatch.setattr(p, "_post_with_retry", lambda *a, **k: FakeResponse(404))
    with pytest.raises(p.ExtractionError, match="已下载"):
        _ollama().complete("sys", "user")


def test_ollama_complete_maps_timeout(monkeypatch):
    def boom(*args, **kwargs):
        raise httpx.TimeoutException("slow")

    monkeypatch.setattr(p, "_post_with_retry", boom)
    with pytest.raises(p.ExtractionError, match="4 分钟"):
        _ollama().complete("sys", "user")


def test_ollama_complete_maps_connection_failure(monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("refused")

    monkeypatch.setattr(p, "_post_with_retry", boom)
    with pytest.raises(p.ExtractionError, match="连不上本地模型服务"):
        _ollama().complete("sys", "user")
# ------------------------------------------------------- Ollama health / models


class _FakeGetResponse:
    def __init__(self, status_code=200, payload=None, *, raise_for_status=None):
        self.status_code = status_code
        self._payload = payload
        self._raise = raise_for_status

    def raise_for_status(self):
        if self._raise:
            raise self._raise

    def json(self):
        return self._payload


def test_ollama_healthy_returns_true_on_first_200(monkeypatch):
    calls = []
    monkeypatch.setattr(p.httpx, "get", lambda *a, **k: (calls.append(1), _FakeGetResponse(200))[1])
    assert p.OllamaProvider().healthy() is True
    assert len(calls) == 1


def test_ollama_healthy_retries_once_then_gives_up(monkeypatch):
    calls = []

    def boom(*args, **kwargs):
        calls.append(1)
        raise OSError("refused")

    monkeypatch.setattr(p.httpx, "get", boom)
    assert p.OllamaProvider().healthy() is False
    assert len(calls) == 2


def test_ollama_healthy_reports_non_200(monkeypatch):
    monkeypatch.setattr(p.httpx, "get", lambda *a, **k: _FakeGetResponse(503))
    assert p.OllamaProvider().healthy() is False


def test_ollama_list_models_sorts_unique_names(monkeypatch):
    payload = {
        "models": [
            {"name": "qwen2.5:7b"},
            {"model": "llama3:8b"},
            {"name": "qwen2.5:7b"},
            {"name": ""},
            {},
        ]
    }
    monkeypatch.setattr(p.httpx, "get", lambda *a, **k: _FakeGetResponse(200, payload))
    assert p.OllamaProvider().list_models() == ["llama3:8b", "qwen2.5:7b"]


def test_ollama_list_models_returns_empty_on_transport_error(monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("refused")

    monkeypatch.setattr(p.httpx, "get", boom)
    assert p.OllamaProvider().list_models() == []


def test_ollama_list_models_returns_empty_on_http_error(monkeypatch):
    monkeypatch.setattr(
        p.httpx,
        "get",
        lambda *a, **k: _FakeGetResponse(500, {}, raise_for_status=RuntimeError("500")),
    )
    assert p.OllamaProvider().list_models() == []


def test_ollama_list_models_ignores_non_dict_payload(monkeypatch):
    monkeypatch.setattr(p.httpx, "get", lambda *a, **k: _FakeGetResponse(200, ["oops"]))
    assert p.OllamaProvider().list_models() == []
