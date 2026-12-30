"""抽取管线的规则层：引用定位、12 条拒绝规则、事实复核、分页窗口与水位推进。

这些规则决定了「哪些聊天内容会被记进对方档案」，是最容易产生错误画像的地方。
"""

import json

import pytest

from app import db
from app.extract import pipeline
from app.extract.provider import ExtractionError
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import messages as rm
from app.repo import sources as rs


class FakeProvider:
    name = "fake"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        reply = self.replies.pop(0) if self.replies else []
        return json.dumps(reply, ensure_ascii=False)


@pytest.fixture
def conn(tmp_data):
    db.init_db()
    connection = db.connect()
    yield connection
    connection.close()


def _seed(conn, rows, name="抽取对象"):
    cid = rc.create_contact(conn, name)
    sid = rs.create_source(conn, "chat", "x.csv")
    rm.insert_messages(conn, cid, sid, rows)
    return cid


def _row(id_, ts, sender, text):
    return {"id": id_, "ts": ts, "sender": sender, "text": text}


# --------------------------------------------------------------- build_chunks


def test_build_chunks_of_empty_input_is_empty():
    assert pipeline.build_chunks([]) == []


def test_build_chunks_splits_on_character_budget_without_losing_rows():
    rows = [_row(i, "2024-01-01T10:00:00", "them", "a" * 5960) for i in range(2)]
    chunks = pipeline.build_chunks(rows)
    assert len(chunks) == 2
    assert [len(chunk) for chunk in chunks] == [1, 1]
    assert [row["id"] for chunk in chunks for row in chunk] == [0, 1]


def test_build_chunks_caps_messages_per_chunk():
    rows = [_row(i, "2024-01-01T10:00:00", "them", "") for i in range(200)]
    chunks = pipeline.build_chunks(rows)
    assert [len(chunk) for chunk in chunks] == [pipeline.MAX_MESSAGES, 50]
    assert sum(len(chunk) for chunk in chunks) == 200


def test_build_chunks_keeps_chat_order():
    rows = [_row(i, f"2024-01-01T10:0{i}:00", "them", "hi") for i in range(4)]
    flat = [row["id"] for chunk in pipeline.build_chunks(rows) for row in chunk]
    assert flat == [0, 1, 2, 3]


def test_render_labels_speakers_and_passes_through_raw_names():
    text = pipeline._render(
        [
            _row(1, "2024-01-01T10:00:00", "me", "你好"),
            _row(2, "2024-01-01T10:01:00", "them", "在的"),
            _row(3, "2024-01-01T10:02:00", "张三", "第三方导入的原始名"),
        ]
    )
    assert text == (
        "[2024-01-01T10:00:00] 我: 你好\n"
        "[2024-01-01T10:01:00] 对方: 在的\n"
        "[2024-01-01T10:02:00] 张三: 第三方导入的原始名"
    )


# --------------------------------------------------------------------- _locate


def test_locate_requires_at_least_four_characters():
    chunk = [_row(1, "t", "them", "在吗")]
    assert pipeline._locate("在吗", chunk) is None
    assert pipeline._locate("  在吗  ", chunk) is None


def test_locate_returns_none_when_quote_is_absent():
    chunk = [_row(1, "t", "them", "我养了两只猫")]
    assert pipeline._locate("我养了三只狗", chunk) is None


def test_locate_prefers_the_other_party_over_my_own_message():
    chunk = [
        _row(1, "t1", "me", "我明天去练车"),
        _row(2, "t2", "them", "我明天去练车"),
    ]
    assert pipeline._locate("我明天去练车", chunk)["id"] == 2


def test_locate_falls_back_to_my_message_when_only_i_said_it():
    chunk = [_row(7, "t", "me", "我最近在学游泳")]
    assert pipeline._locate("我最近在学游泳", chunk)["id"] == 7


def test_locate_returns_last_hit_when_both_sides_repeat_distinct_text():
    chunk = [
        _row(1, "t1", "them", "我在学吉他，真的"),
        _row(2, "t2", "them", "我在学吉他啊"),
    ]
    assert pipeline._locate("我在学吉他", chunk)["id"] == 2


# ------------------------------------------------------------------- _validate


def _item(**overrides):
    base = {"field": "职业", "value": "学生", "quote": "我是学生", "confidence": 0.9}
    base.update(overrides)
    return base


def _chunk(text="我是学生", sender="them", id_=1):
    return [_row(id_, "2024-03-01T10:00:00", sender, text)]


@pytest.mark.parametrize(
    "item,chunk",
    [
        # 规则 1-6：未知字段 / 空值 / 空引文 / 称呼偏好 / 引文不存在 / 我自己的消息
        (_item(field="野生字段"), _chunk()),
        (_item(value="   "), _chunk()),
        (_item(quote=""), _chunk()),
        (_item(field="称呼偏好", value="小明", quote="我是小明"), _chunk("我是小明")),
        (_item(quote="原文里没有这句"), _chunk()),
        (_item(), _chunk(sender="me")),
        # 规则 7：对方在说「你」，7 个标记逐个覆盖（你要/你会/你可以/你继续/你去/你打算/你想）
        # quote 必须与 chunk 原文一致：否则会先被规则 5「引文不存在」拦掉，
        # 标记判断形同虚设（删掉标记元组里的任一项，本组也会照样通过）。
        (_item(quote="你要去练车么"), _chunk("你要去练车么")),
        (_item(quote="你会喜欢这个的"), _chunk("你会喜欢这个的")),
        (_item(quote="你可以早点过来"), _chunk("你可以早点过来")),
        (_item(quote="你继续改一下"), _chunk("你继续改一下")),
        (_item(quote="你去过杭州"), _chunk("你去过杭州")),
        (_item(quote="你打算什么时候走"), _chunk("你打算什么时候走")),
        (_item(quote="你想太多了"), _chunk("你想太多了")),
        # 规则 8：纯提问（无「我」+ 问号结尾）
        (_item(quote="你今天有空吗？"), _chunk("你今天有空吗？")),
    ],
)
def test_validate_rejects_untrustworthy_items(item, chunk):
    assert pipeline._validate([item], chunk) == []


def test_validate_rejects_pure_question_without_me():
    text = "明天你有空吗？"
    assert pipeline._validate([_item(quote=text)], _chunk(text)) == []


def test_validate_accepts_personal_statement_and_attaches_source():
    item = _item(quote="我在杭州上班", field="所在城市", value="杭州")
    result = pipeline._validate([item], _chunk("我在杭州上班"))
    assert len(result) == 1
    assert result[0] == {
        "field": "所在城市",
        "value": "杭州",
        "quote": "我在杭州上班",
        "confidence": 0.9,
        "observed_at": "2024-03-01T10:00:00",
        "message_id": 1,
    }


def test_validate_keeps_quote_mentioning_both_sides():
    text = "你说我该去吗？"
    assert len(pipeline._validate([_item(quote=text)], _chunk(text))) == 1


@pytest.mark.parametrize(
    "raw,expected",
    [("abc", 0.0), (None, 0.0), (2, 1.0), (-1, 0.0), ("0.85", 0.85)],
)
def test_validate_clamps_confidence(raw, expected):
    result = pipeline._validate([_item(confidence=raw)], _chunk())
    assert result[0]["confidence"] == expected


def test_validate_drops_all_items_of_mixed_batch_selectively():
    chunk = [
        _row(1, "t1", "them", "我在学吉他"),
        _row(2, "t2", "me", "我最近在学游泳"),
    ]
    items = [
        _item(field="活动偏好", value="吉他", quote="我在学吉他"),
        _item(field="活动偏好", value="游泳", quote="我最近在学游泳"),
        _item(field="不存在", value="x", quote="我在学吉他"),
    ]
    kept = pipeline._validate(items, chunk)
    assert [(fact["field"], fact["value"]) for fact in kept] == [("活动偏好", "吉他")]


# --------------------------------------------------------------- _verify_facts


def test_verify_facts_skips_provider_when_no_risky_field():
    facts = [{"field": "活动偏好", "value": "吉他", "message_id": 1}]
    provider = FakeProvider([])
    assert pipeline._verify_facts(provider, _chunk(), facts) is facts
    assert provider.calls == []


def test_verify_facts_keeps_original_result_when_reply_cannot_be_parsed():
    chunk = [
        _row(1, "2024-01-01T10:00:00", "them", "我在杭州上班"),
        _row(2, "2024-01-01T10:01:00", "them", "下周去重庆"),
    ]
    facts = [
        {"field": "所在城市", "value": "杭州", "quote": "我在杭州上班", "message_id": 1},
        {"field": "近期计划", "value": "重庆", "quote": "下周去重庆", "message_id": 2},
    ]
    # 复核器返回裸数组（不是 {"keep": [...]}），解析失败时必须保留原事实
    assert pipeline._verify_facts(FakeProvider([[2]]), chunk, facts) == facts


def test_verify_facts_keeps_only_approved_candidates():
    chunk = [
        _row(1, "2024-01-01T10:00:00", "them", "我在杭州上班"),
        _row(2, "2024-01-01T10:01:00", "them", "下周去重庆"),
    ]
    facts = [
        {"field": "所在城市", "value": "杭州", "quote": "我在杭州上班", "message_id": 1},
        {"field": "近期计划", "value": "重庆", "quote": "下周去重庆", "message_id": 2},
    ]
    provider = FakeProvider([])
    provider.complete = lambda system, user: '{"keep": [2]}'
    kept = pipeline._verify_facts(provider, chunk, facts)
    assert [fact["value"] for fact in kept] == ["重庆"]


def test_verify_facts_rejects_everything_when_keep_is_empty():
    chunk = [_row(1, "t", "them", "我在杭州上班")]
    facts = [{"field": "所在城市", "value": "杭州", "quote": "我在杭州上班", "message_id": 1}]
    provider = FakeProvider([])
    provider.complete = lambda system, user: '{"keep": []}'
    assert pipeline._verify_facts(provider, chunk, facts) == []


def test_verify_facts_keeps_unverifiable_fact_when_message_missing():
    facts = [{"field": "职业", "value": "学生", "quote": "我是学生", "message_id": 999}]
    provider = FakeProvider([])
    assert pipeline._verify_facts(provider, _chunk(), facts) == facts
    assert provider.calls == []


def test_verify_facts_builds_context_window_around_source():
    chunk = [_row(i, f"t{i}", "them", f"第{i}句") for i in range(20)]
    chunk[10]["text"] = "我在杭州上班"
    facts = [{"field": "所在城市", "value": "杭州", "quote": "我在杭州上班", "message_id": 10}]
    captured = {}

    def complete(system, user):
        captured["user"] = user
        return '{"keep": [1]}'

    provider = FakeProvider([])
    provider.complete = complete
    pipeline._verify_facts(provider, chunk, facts)
    lines = captured["user"].splitlines()
    assert "候选 1" in lines[0]
    assert ">> 对方: 我在杭州上班" in lines
    # 前后各 5 句 → 11 行上下文 + 4 行头部
    assert sum(1 for line in lines if line.startswith((">> ", "对方: ", "我: "))) == 11


def test_verify_facts_survives_provider_exception():
    chunk = [_row(1, "t", "them", "我在杭州上班")]
    facts = [{"field": "所在城市", "value": "杭州", "quote": "我在杭州上班", "message_id": 1}]

    def boom(system, user):
        raise ExtractionError("模型挂了")

    provider = FakeProvider([])
    provider.complete = boom
    assert pipeline._verify_facts(provider, chunk, facts) == facts


# -------------------------------------------------------- rows / window / estimate


@pytest.fixture
def seeded(conn):
    cid = _seed(
        conn,
        [
            ("2024-01-01T10:00:00", "them", "第一条"),
            ("2024-01-01T10:00:00", "them", "第二条"),
            ("2024-01-01T11:00:00", "them", "第三条"),
        ],
    )
    return conn, cid


def test_fetch_rows_without_watermark_returns_everything_in_order(seeded):
    conn, cid = seeded
    rows = pipeline._fetch_rows(conn, cid)
    assert [row["text"] for row in rows] == ["第一条", "第二条", "第三条"]


def test_fetch_rows_inclusive_watermark_does_not_drop_same_timestamp(seeded):
    conn, cid = seeded
    rows = pipeline._fetch_rows(conn, cid, after_ts="2024-01-01T10:00:00", inclusive=True)
    assert [row["id"] for row in rows] == [1, 2, 3]


def test_fetch_rows_exclusive_watermark_skips_whole_second(seeded):
    conn, cid = seeded
    rows = pipeline._fetch_rows(conn, cid, after_ts="2024-01-01T10:00:00")
    assert [row["text"] for row in rows] == ["第三条"]


def test_fetch_rows_uses_id_tiebreaker_inside_same_second(seeded):
    conn, cid = seeded
    rows = pipeline._fetch_rows(
        conn, cid, after_ts="2024-01-01T10:00:00", after_id=1
    )
    assert [row["id"] for row in rows] == [2, 3]


def test_fetch_rows_honours_limit(seeded):
    conn, cid = seeded
    assert len(pipeline._fetch_rows(conn, cid, limit=1)) == 1


def test_count_rows_uses_ge_for_legacy_watermark(seeded):
    conn, cid = seeded
    assert pipeline.count_rows(conn, cid, since="2024-01-01T10:00:00") == 3


def test_count_rows_uses_id_tiebreaker_when_available(seeded):
    conn, cid = seeded
    assert (
        pipeline.count_rows(
            conn, cid, since="2024-01-01T10:00:00", since_id=1
        )
        == 2
    )


def test_resolve_window_defaults_to_limit_and_falls_back(seeded):
    conn, cid = seeded
    assert pipeline._resolve_window(conn, cid, None, 2, False) == (None, 3, 2)


def test_resolve_window_full_ignores_limit(seeded):
    conn, cid = seeded
    assert pipeline._resolve_window(conn, cid, None, 1, True) == (None, 3, 3)


def test_resolve_window_falls_back_to_recent_messages(seeded):
    conn, cid = seeded
    assert pipeline._resolve_window(conn, cid, "2999-01-01T00:00:00", 5, False) == (
        None,
        3,
        3,
    )


def test_resolve_window_keeps_empty_watermark_when_fallback_disabled(seeded):
    conn, cid = seeded
    since, total, window = pipeline._resolve_window(
        conn, cid, "2999-01-01T00:00:00", 5, False, allow_fallback=False
    )
    assert (since, total, window) == ("2999-01-01T00:00:00", 0, 0)


def test_resolve_window_without_limit_covers_all(seeded):
    conn, cid = seeded
    assert pipeline._resolve_window(conn, cid, None, None, False)[2] == 3


def test_estimate_reports_ollama_cold_start_and_budget(seeded):
    conn, cid = seeded
    body = pipeline.estimate(conn, cid, None, None, provider_kind="ollama")
    assert body["messages"] == 3
    assert body["total_messages"] == 3
    assert body["chunks"] == 1
    assert body["chars"] == len("第一条") + len("第二条") + len("第三条")
    assert body["est_tokens"] == int(body["chars"] * 0.95)
    assert body["coverage"] == 1.0
    assert body["has_more"] is False
    assert body["cold_start"] is True
    assert body["est_seconds_min"] == int(20 * 0.8) + 60
    assert body["est_seconds_max"] == int(20 * 1.4) + 150


def test_estimate_cloud_has_no_cold_start(seeded):
    conn, cid = seeded
    body = pipeline.estimate(conn, cid, None, None, provider_kind="cloud")
    assert body["cold_start"] is False
    assert body["est_seconds_max"] == int(4 * 1.4)


def test_estimate_window_smaller_than_total_reports_remaining(seeded):
    conn, cid = seeded
    body = pipeline.estimate(conn, cid, None, 1)
    assert (body["messages"], body["has_more"], body["remaining"]) == (1, True, 2)
    assert body["coverage"] == 0.333


def test_estimate_on_empty_contact_is_zeroed(conn):
    cid = rc.create_contact(conn, "空对象")
    body = pipeline.estimate(conn, cid, None, None)
    assert body["chunks"] == 0
    assert body["coverage"] == 0.0
    assert body["remaining"] == 0
    assert body["est_seconds_min"] == 0


# ------------------------------------------------------------------------ run


def test_run_without_messages_raises(conn):
    cid = rc.create_contact(conn, "空对象")
    with pytest.raises(ExtractionError, match="没有可抽取"):
        pipeline.run(conn, cid, FakeProvider([]))


def test_run_inserts_active_fact_and_sets_watermark(conn):
    cid = _seed(conn, [("2024-03-01T10:00:00", "them", "我最近在学吉他")])
    provider = FakeProvider(
        [[{"field": "活动偏好", "value": "吉他", "quote": "我最近在学吉他", "confidence": 0.9}]]
    )
    result = pipeline.run(conn, cid, provider)
    assert (result.chunks, result.inserted, result.pending, result.dropped) == (1, 1, 0, 0)
    assert (result.messages, result.has_more, result.remaining) == (1, False, 0)
    assert (result.watermark, result.watermark_id) == ("2024-03-01T10:00:00", 1)
    facts = rf.list_facts(conn, cid)
    assert [(fact["value"], fact["status"]) for fact in facts] == [("吉他", "active")]


@pytest.mark.parametrize("confidence,status", [(0.7, "active"), (0.69, "pending"), (0.2, "pending")])
def test_run_uses_active_threshold_for_status(conn, confidence, status):
    cid = _seed(conn, [("2024-03-01T10:00:00", "them", "我在学吉他")])
    provider = FakeProvider(
        [[{"field": "活动偏好", "value": "吉他", "quote": "我在学吉他", "confidence": confidence}]]
    )
    result = pipeline.run(conn, cid, provider)
    assert result.inserted == (1 if status == "active" else 0)
    assert result.pending == (0 if status == "active" else 1)
    assert rf.list_facts(conn, cid)[0]["status"] == status


def test_run_drops_duplicate_fact_on_second_pass(conn):
    cid = _seed(conn, [("2024-03-01T10:00:00", "them", "我在学吉他")])
    reply = [{"field": "活动偏好", "value": "吉他", "quote": "我在学吉他", "confidence": 0.9}]
    pipeline.run(conn, cid, FakeProvider([reply]))
    second = pipeline.run(conn, cid, FakeProvider([reply]))
    assert (second.inserted, second.dropped) == (0, 1)
    assert len(rf.list_facts(conn, cid)) == 1


def test_run_full_mode_processes_every_batch(conn):
    cid = _seed(
        conn,
        [(f"2024-03-01T10:0{i}:00", "them", f"第{i}条消息") for i in range(5)],
    )
    provider = FakeProvider(
        [[{"field": "活动偏好", "value": "吉他", "quote": "第0条消息", "confidence": 0.9}]] * 5
    )
    result = pipeline.run(conn, cid, provider, full=True, limit=2)
    assert result.messages == 5
    assert result.chunks == 3
    assert result.has_more is False
    assert len(provider.calls) == 3


def test_run_stops_when_progress_returns_false(conn):
    cid = _seed(
        conn,
        [(f"2024-03-01T10:0{i}:00", "them", f"第{i}条消息") for i in range(4)],
    )
    calls = []

    def progress(done, total, covered):
        calls.append((done, total, covered))
        return False

    result = pipeline.run(
        conn,
        cid,
        FakeProvider([[{"field": "活动偏好", "value": "x", "quote": "第0条消息"}]] * 2),
        progress=progress,
        limit=2,
    )
    assert result.cancelled is True
    assert result.messages == 0
    assert result.has_more is True
    assert result.remaining == 4
    assert calls[0][0] == 0


def test_run_limit_smaller_than_total_reports_has_more(conn):
    cid = _seed(
        conn,
        [(f"2024-03-01T10:0{i}:00", "them", f"第{i}条消息") for i in range(3)],
    )
    result = pipeline.run(
        conn,
        cid,
        FakeProvider([[{"field": "活动偏好", "value": "x", "quote": "第0条消息"}]]),
        limit=1,
    )
    assert (result.messages, result.has_more, result.remaining) == (1, True, 2)


def test_run_drops_items_rejected_by_validate(conn):
    cid = _seed(conn, [("2024-03-01T10:00:00", "them", "我最近在学吉他")])
    provider = FakeProvider(
        [
            [
                {"field": "活动偏好", "value": "游泳", "quote": "原文没有这句", "confidence": 0.9},
                {"field": "活动偏好", "value": "吉他", "quote": "我最近在学吉他", "confidence": 0.9},
            ]
        ]
    )
    result = pipeline.run(conn, cid, provider)
    assert (result.inserted, result.dropped) == (1, 0)
    assert [fact["value"] for fact in rf.list_facts(conn, cid)] == ["吉他"]



# ------------------------------------------------ v0.3.0: overlap / known / mode / dedupe / note


def test_run_injects_overlap_context_without_extracting_from_it(conn):
    rows = [
        ("2024-03-01T10:00:00", "me", "你对什么过敏？"),
        ("2024-03-01T10:01:00", "them", "我对海鲜过敏"),
        ("2024-03-01T10:02:00", "them", "我在深圳上班"),
    ]
    cid = _seed(conn, rows)
    provider = FakeProvider(
        [
            [
                # 试图引用只读上文：不在本片内，必须被 _validate 拒绝
                {"field": "过敏", "value": "海鲜过敏", "quote": "我对海鲜过敏", "confidence": 0.9},
                {"field": "所在城市", "value": "深圳", "quote": "我在深圳上班", "confidence": 0.9},
            ],
            {"keep": [1]},
        ]
    )
    result = pipeline.run(
        conn,
        cid,
        provider,
        since="2024-03-01T10:02:00",
        allow_fallback=False,
    )
    assert len(provider.calls) == 2
    user_prompt = provider.calls[0][1]
    verify_prompt = provider.calls[1][1]
    assert "【上文参考" in user_prompt
    assert "你对什么过敏？" in user_prompt
    assert "我对海鲜过敏" in user_prompt
    assert "【本段待抽取对话】" in user_prompt
    assert "你对什么过敏？" in verify_prompt
    assert result.inserted == 1
    assert [f["value"] for f in rf.list_facts(conn, cid)] == ["深圳"]


def test_run_injects_known_profile_summary_and_skips_when_empty(conn):
    cid = _seed(conn, [("2024-03-01T10:00:00", "them", "我下周去样例城市丙出差")])
    empty_prov = FakeProvider([[]])
    pipeline.run(conn, cid, empty_prov)
    assert "【已知档案" not in empty_prov.calls[0][1]

    rf.insert_fact(
        conn, cid, "所在城市", "杭州", 0.95, "我在杭州", "2024-03-01T09:00:00", "active"
    )
    prov = FakeProvider([[]])
    pipeline.run(conn, cid, prov)
    assert "【已知档案" in prov.calls[0][1]
    assert "所在城市：杭州" in prov.calls[0][1]


def test_verify_facts_reads_context_rows_before_chunk_start():
    context_rows = [
        _row(1, "t1", "me", "你有什么忌口吗？"),
        _row(2, "t2", "them", "去年试过一次"),
    ]
    chunk = [_row(3, "t3", "them", "不吃海鲜")]
    facts = [{"field": "饮食忌口", "value": "不吃海鲜", "quote": "不吃海鲜", "message_id": 3}]
    captured = {}

    def complete(system, user):
        captured["user"] = user
        return '{"keep": [1]}'

    provider = FakeProvider([])
    provider.complete = complete
    kept = pipeline._verify_facts(provider, chunk, facts, context_rows=context_rows)
    assert len(kept) == 1
    assert "你有什么忌口吗？" in captured["user"]
    assert ">> 对方: 不吃海鲜" in captured["user"]


def test_facts_only_mode_filters_soft_fields_in_prompt_and_validate(conn):
    from app.extract import fields as fmeta

    cid = _seed(conn, [("2024-03-01T10:00:00", "them", "我喜欢爬山，也在深圳工作")])
    provider = FakeProvider(
        [
            [
                {"field": "活动偏好", "value": "爬山", "quote": "我喜欢爬山", "confidence": 0.9},
                {"field": "所在城市", "value": "深圳", "quote": "在深圳工作", "confidence": 0.9},
            ]
        ]
    )
    result = pipeline.run(conn, cid, provider, mode="facts_only")
    system_prompt = provider.calls[0][0]
    for soft in fmeta.SOFT_PREFERENCE_FIELDS:
        assert soft not in system_prompt
    assert result.inserted == 1
    assert [(f["field"], f["value"]) for f in rf.list_facts(conn, cid)] == [("所在城市", "深圳")]


def test_normalize_value_dedupes_synonyms_but_keeps_distinct_ids(conn):
    cid = rc.create_contact(conn, "归一对象")
    first = rf.insert_fact(conn, cid, "所在城市", "目前在深圳", 0.9, "q1", "2024-03-01T10:00:00", "active")
    dup = rf.insert_fact(conn, cid, "所在城市", "深圳", 0.9, "q2", "2024-03-10T10:00:00", "active")
    assert first is not None
    assert dup is None

    a = rf.insert_fact(conn, cid, "活动偏好", "甲-0", 0.9, "q3", "2024-03-01T10:00:00", "active")
    b = rf.insert_fact(conn, cid, "活动偏好", "甲-1", 0.9, "q4", "2024-03-01T10:00:00", "active")
    assert a is not None and b is not None and a != b


def test_extract_note_endpoint_and_errors(tmp_data):
    from fastapi.testclient import TestClient

    from app.api import extract as extract_api
    from app.main import app

    db.init_db()
    client = TestClient(app)
    created = client.post(
        "/api/notes",
        json={"contact_name": "笔记对象", "text": "他说海鲜过敏，下周去样例城市丙出差"},
    ).json()
    event_id = created["event_id"]
    contact_id = created["contact_id"]

    assert client.post("/api/notes/99999/extract", json={}).status_code == 404
    assert client.post(f"/api/notes/{event_id}/extract", json={"mode": "bad"}).status_code == 400

    extract_api.set_provider(
        FakeProvider(
            [
                [
                    {"field": "过敏", "value": "海鲜过敏", "quote": "海鲜过敏", "confidence": 0.95},
                    {"field": "活动偏好", "value": "爬山", "quote": "海鲜过敏", "confidence": 0.95},
                ]
            ]
        )
    )
    try:
        resp = client.post(f"/api/notes/{event_id}/extract", json={"mode": "facts_only"})
    finally:
        extract_api.set_provider(None)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["contact_id"] == contact_id
    assert body["inserted"] == 1

    with db.connect() as conn:
        facts = rf.list_facts(conn, contact_id)
    assert len(facts) == 1
    assert facts[0]["source_type"] == "note"
    assert facts[0]["source_id"] == event_id
    assert facts[0]["field"] == "过敏"
