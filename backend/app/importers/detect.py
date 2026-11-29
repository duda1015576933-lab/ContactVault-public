from __future__ import annotations

from pathlib import Path

from app.importers.base import Importer
from app.importers.csv_importer import CsvImporter
from app.importers.txt_importer import TxtImporter

UPLOAD_SUFFIXES = frozenset({".csv", ".txt", ".md"})


def detect_importer(path: Path) -> Importer | None:
    candidates: list[Importer] = [CsvImporter(), TxtImporter()]
    for importer in candidates:
        if importer.supports(path):
            return importer
    return None


def supported_suffixes() -> frozenset[str]:
    """派发器实际接受的后缀；测试用它断言与 UPLOAD_SUFFIXES 完全一致。"""
    return frozenset(
        suffix for suffix in UPLOAD_SUFFIXES if detect_importer(Path(f"x{suffix}"))
    )