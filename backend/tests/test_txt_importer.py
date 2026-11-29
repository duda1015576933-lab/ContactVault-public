from pathlib import Path

from app.importers.txt_importer import TxtImporter

FIX = Path(__file__).parent / "fixtures"


def test_parses_timestamp_sender_colon_lines():
    rows = TxtImporter().parse(FIX / "chat.txt", TxtImporter().preview(FIX / "chat.txt").mapping)
    assert rows[0].ts == "2024-03-01T20:00:00"
    assert rows[0].sender == "张三"
    assert rows[0].text == "我下个月去样例城市丙"


def test_continuation_line_appends_to_previous_message():
    rows = TxtImporter().parse(FIX / "chat.txt", TxtImporter().preview(FIX / "chat.txt").mapping)
    assert rows[1].text == "出差还是玩\n续行内容"