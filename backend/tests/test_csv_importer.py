from pathlib import Path

from app.importers import detect
from app.importers.csv_importer import CsvImporter

FIX = Path(__file__).parent / "fixtures"


def test_preview_detects_bom_utf8_and_header_mapping():
    p = CsvImporter().preview(FIX / "chat_utf8.csv")
    assert p.total_rows == 2
    assert p.mapping == {"ts": "时间", "sender": "发送人", "text": "内容"}
    assert p.sample[0].text == "最近在学吉他"


def test_gbk_without_header_is_decoded_not_mojibake():
    p = CsvImporter().preview(FIX / "chat_gbk.csv")
    assert p.mapping["text"] == "2"
    assert p.sample[0].text == "周末去爬山了"
    assert any("编码" in w for w in p.warnings)


def test_detect_picks_csv_importer():
    assert isinstance(detect.detect_importer(FIX / "chat_utf8.csv"), CsvImporter)