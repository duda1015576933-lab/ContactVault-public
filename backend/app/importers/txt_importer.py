from __future__ import annotations

import re
from pathlib import Path

from app.importers.base import ImportPreview, ParsedRow
from app.importers.csv_importer import collect_senders, normalize_time, read_text

LINE_RE = re.compile(
    r"^(?P<ts>\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]\d{1,2}:\d{2}(:\d{2})?)"
    r"\s+(?P<sender>[^:：]{1,20})[:：]\s*(?P<text>.*)$"
)

BRACKET_RE = re.compile(
    r"^\[(?P<ts>\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]\d{1,2}:\d{2}(:\d{2})?)\]"
    r"\s*(?P<sender>[^:：]{1,20})[:：]\s*(?P<text>.*)$"
)

# 常见 QQ / 微信导出工具两行格式：「发送人 2024-03-01 20:00:00\n正文」
HEADER_RE = re.compile(
    r"^(?P<sender>[^\d\s][^\s:：]{0,29})\s+"
    r"(?P<ts>\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]\d{1,2}:\d{2}(:\d{2})?)\s*$"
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
            senders=collect_senders(rows),
        )

    def parse(self, path: Path, mapping: dict[str, str]) -> list[ParsedRow]:
        text, _, _ = read_text(path)
        return self._parse_text(text)

    def _parse_text(self, text: str) -> list[ParsedRow]:
        rows: list[ParsedRow] = []
        pending_header: tuple[str, str] | None = None
        for line in text.splitlines():
            match = LINE_RE.match(line) or BRACKET_RE.match(line)
            if match:
                pending_header = None
                rows.append(
                    ParsedRow(
                        ts=normalize_time(match.group("ts")),
                        sender=match.group("sender").strip(),
                        text=match.group("text").strip(),
                    )
                )
                continue
            header = HEADER_RE.match(line.strip())
            if header:
                pending_header = (
                    normalize_time(header.group("ts")),
                    header.group("sender").strip(),
                )
                continue
            stripped = line.strip()
            if not stripped:
                continue
            if pending_header is not None:
                rows.append(
                    ParsedRow(
                        ts=pending_header[0],
                        sender=pending_header[1],
                        text=stripped,
                    )
                )
                pending_header = None
            elif rows:
                rows[-1] = ParsedRow(
                    ts=rows[-1].ts,
                    sender=rows[-1].sender,
                    text=f"{rows[-1].text}\n{stripped}",
                )
        return rows