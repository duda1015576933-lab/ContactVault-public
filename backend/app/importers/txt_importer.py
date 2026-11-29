from __future__ import annotations

import re
from pathlib import Path

from app.importers.base import ImportPreview, ParsedRow
from app.importers.csv_importer import normalize_time, read_text

LINE_RE = re.compile(
    r"^(?P<ts>\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]\d{1,2}:\d{2}(:\d{2})?)"
    r"\s+(?P<sender>[^:：]{1,20})[:：]\s*(?P<text>.*)$"
)

MAPPING = {"ts": "line", "sender": "prefix", "text": "rest"}


class TxtImporter:
    kind = "txt"

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in {".txt", ".md"}

    def preview(self, path: Path, mapping: dict[str, str] | None = None) -> ImportPreview:
        text, _, warnings = read_text(path)
        rows = self._parse_text(text)
        if not rows:
            warnings.append("没有识别到「时间 发送人: 内容」格式的行")
        return ImportPreview(
            kind=self.kind,
            total_rows=len(rows),
            sample=rows[:3],
            mapping=MAPPING,
            contact_guess=path.stem,
            warnings=warnings,
            columns=["line", "prefix", "rest"],
        )

    def parse(self, path: Path, mapping: dict[str, str]) -> list[ParsedRow]:
        text, _, _ = read_text(path)
        return self._parse_text(text)

    def _parse_text(self, text: str) -> list[ParsedRow]:
        rows: list[ParsedRow] = []
        for line in text.splitlines():
            match = LINE_RE.match(line)
            if match:
                rows.append(
                    ParsedRow(
                        ts=normalize_time(match.group("ts")),
                        sender=match.group("sender").strip(),
                        text=match.group("text").strip(),
                    )
                )
            elif rows and line.strip():
                rows[-1] = ParsedRow(
                    ts=rows[-1].ts,
                    sender=rows[-1].sender,
                    text=f"{rows[-1].text}\n{line.strip()}",
                )
        return rows