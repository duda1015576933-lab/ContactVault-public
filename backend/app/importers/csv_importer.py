from __future__ import annotations

import csv
import io
from datetime import datetime
from pathlib import Path

from app.importers.base import ImportPreview, ParsedRow

HEADER_ALIASES = {
    "ts": [
        "时间",
        "日期",
        "发送时间",
        "消息时间",
        "strtime",
        "msg_time",
        "create_time",
        "timestamp",
        "datetime",
        "time",
        "date",
    ],
    "sender": [
        "发送人",
        "发信人",
        "发言人",
        "发送者",
        "昵称",
        "is_sender",
        "issender",
        "sender_name",
        "nickname",
        "remark",
        "from",
        "sender",
    ],
    "text": [
        "内容",
        "消息",
        "消息内容",
        "正文",
        "msg",
        "str_content",
        "strcontent",
        "content",
        "text",
        "message",
    ],
    "contact": [
        "联系人",
        "会话",
        "会话名",
        "对话人",
        "备注名",
        "对方",
        "talker",
        "strtalker",
        "contact",
        "chat_name",
    ],
}

TIME_FORMATS = [
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
]


def normalize_sender(raw: str, self_sender: str | None = None) -> str:
    """将常见导出标志或用户指定的「我」归一为 me / them；未指定且无标志时保持原样。"""
    text = (raw or "").strip()
    if self_sender is not None and self_sender.strip():
        return "me" if text == self_sender.strip() else "them"
    low = text.lower()
    if low in ("1", "true", "me", "self", "我", "自己"):
        return "me"
    if low in ("0", "false", "them", "对方"):
        return "them"
    return text


def collect_senders(rows: list[ParsedRow], limit: int = 30) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for row in rows:
        name = (row.sender or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(name)
        if len(out) >= limit:
            break
    return out


def collect_contacts(rows: list[ParsedRow]) -> list[dict]:
    counts: dict[str, int] = {}
    for row in rows:
        name = (row.contact or "").strip()
        if not name:
            continue
        counts[name] = counts.get(name, 0) + 1
    return [{"name": name, "count": count} for name, count in counts.items()]


def read_text(path: Path) -> tuple[str, str, list[str]]:
    raw = path.read_bytes()
    warnings: list[str] = []
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16",)
    else:
        encodings = ("utf-8-sig", "utf-8", "gb18030")
    for encoding in encodings:
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if encoding == "gb18030":
            warnings.append("已按 gb18030 编码解析，如有乱码请另存为 UTF-8 后重试")
        return text, encoding, warnings
    raise UnicodeDecodeError("utf-8", raw, 0, 1, "无法识别文件编码，请另存为 UTF-8 或 GBK")


def normalize_time(value: str) -> str:
    value = value.strip()
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(value, fmt).isoformat(timespec="seconds")
        except ValueError:
            continue
    if value.isdigit():
        number = int(value)
        if number > 10_000_000_000:
            number //= 1000
        return datetime.fromtimestamp(number).isoformat(timespec="seconds")
    return value


class CsvImporter:
    kind = "csv"

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() == ".csv"

    def _read_rows(self, path: Path) -> tuple[list[list[str]], list[str]]:
        text, _, warnings = read_text(path)
        rows = [row for row in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in row)]
        return rows, warnings

    def _detect_mapping(self, first_row: list[str]) -> tuple[dict[str, str], bool]:
        lowered = [cell.strip().lower() for cell in first_row]
        mapping: dict[str, str] = {}
        used_idx: set[int] = set()
        for key in ("ts", "sender", "text", "contact"):
            aliases = [a.lower() for a in HEADER_ALIASES[key]]
            for idx, cell in enumerate(lowered):
                if idx in used_idx:
                    continue
                if cell in aliases:
                    mapping[key] = first_row[idx].strip()
                    used_idx.add(idx)
                    break
        has_header = all(k in mapping for k in ("ts", "sender", "text"))
        if not has_header:
            mapping = {"ts": "0", "sender": "1", "text": "2"}
        return mapping, has_header

    def _resolve(self, first_row: list[str], mapping: dict[str, str]) -> dict[str, int]:
        lowered = [cell.strip().lower() for cell in first_row]
        resolved: dict[str, int] = {}
        for key, value in mapping.items():
            if value is None or not str(value).strip():
                continue
            name = str(value).strip().lower()
            if name in lowered:
                resolved[key] = lowered.index(name)
            else:
                resolved[key] = int(value)
        return resolved

    def preview(self, path: Path, mapping: dict[str, str] | None = None) -> ImportPreview:
        rows, warnings = self._read_rows(path)
        first = rows[0] if rows else []
        detected, has_header = self._detect_mapping(first)
        if not has_header:
            warnings.append("未检测到表头，已按列位置解析")
        data_rows = rows[1:] if has_header else rows
        final_mapping = mapping or detected
        indexes = self._resolve(first, final_mapping)
        parsed = [self._to_parsed(row, indexes) for row in data_rows]
        return ImportPreview(
            kind=self.kind,
            total_rows=len(parsed),
            sample=parsed[:3],
            mapping=final_mapping,
            contact_guess=path.stem,
            warnings=warnings,
            columns=first if has_header else ["0", "1", "2"],
            senders=collect_senders(parsed),
            contacts_detected=collect_contacts(parsed) if "contact" in indexes else [],
        )

    def parse(self, path: Path, mapping: dict[str, str]) -> list[ParsedRow]:
        rows, _ = self._read_rows(path)
        first = rows[0] if rows else []
        _, has_header = self._detect_mapping(first)
        data_rows = rows[1:] if has_header else rows
        indexes = self._resolve(first, mapping)
        return [self._to_parsed(row, indexes) for row in data_rows]

    def _to_parsed(self, row: list[str], indexes: dict[str, int]) -> ParsedRow:
        def cell(key: str) -> str:
            idx = indexes.get(key)
            if idx is None or idx >= len(row):
                return ""
            return row[idx].strip()

        return ParsedRow(
            ts=normalize_time(cell("ts")),
            sender=cell("sender"),
            text=cell("text"),
            contact=cell("contact"),
        )