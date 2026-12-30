from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass
class ParsedRow:
    ts: str
    sender: str
    text: str
    contact: str = ""


@dataclass
class ImportPreview:
    kind: str
    total_rows: int
    sample: list[ParsedRow] = field(default_factory=list)
    mapping: dict[str, str] = field(default_factory=dict)
    contact_guess: str | None = None
    warnings: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    senders: list[str] = field(default_factory=list)
    contacts_detected: list[dict] = field(default_factory=list)


class Importer(Protocol):
    kind: str

    def supports(self, path: Path) -> bool: ...

    def preview(self, path: Path, mapping: dict[str, str] | None = None) -> ImportPreview: ...

    def parse(self, path: Path, mapping: dict[str, str]) -> list[ParsedRow]: ...