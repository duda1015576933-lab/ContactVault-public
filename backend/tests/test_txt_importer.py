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



def test_parses_bracket_and_two_line_formats(tmp_path):
    sample = tmp_path / "export.txt"
    sample.write_text(
        "[2025-05-01 10:00:00] 小王: 周末去爬山\n"
        "小李 2025-05-01 10:01:00\n"
        "好呀，我带水\n",
        encoding="utf-8",
    )
    importer = TxtImporter()
    preview = importer.preview(sample)
    assert preview.total_rows == 2
    assert preview.senders == ["小王", "小李"]
    rows = importer.parse(sample, preview.mapping)
    assert [(r.sender, r.text) for r in rows] == [
        ("小王", "周末去爬山"),
        ("小李", "好呀，我带水"),
    ]
