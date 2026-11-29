from app.extract.pipeline import _validate


def _item(quote: str) -> dict:
    return {"field": "职业", "value": "学生", "quote": quote, "confidence": 0.9}


def _chunk(text: str, sender: str = "them") -> list[dict]:
    return [{"id": 1, "ts": "2026-01-01T10:00:00", "sender": sender, "text": text}]


def test_question_about_me_is_not_contact_fact():
    assert _validate([_item("明天你要去练车么")], _chunk("明天你要去练车么")) == []


def test_instruction_to_me_is_not_contact_fact():
    text = "文颜，你继续修改下"
    assert _validate([_item(text)], _chunk(text)) == []


def test_contact_self_statement_is_kept():
    text = "我明天去练车"
    assert len(_validate([_item(text)], _chunk(text))) == 1


def test_my_own_message_is_rejected():
    text = "我明天去练车"
    assert _validate([_item(text)], _chunk(text, sender="me")) == []
def test_nickname_is_never_auto_extracted():
    text = "我是小明"
    item = {"field": "称呼偏好", "value": "自称小明", "quote": text, "confidence": 0.9}
    assert _validate([item], _chunk(text)) == []
