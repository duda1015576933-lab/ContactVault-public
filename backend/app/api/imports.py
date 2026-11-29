from __future__ import annotations

import os
import re
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app import config
from app.api.contacts import get_conn
from app.importers.detect import UPLOAD_SUFFIXES, detect_importer
from app.repo import contacts as rc
from app.repo import followups as rfu
from app.repo import messages as rm
from app.repo import sources as rs

router = APIRouter(prefix="/api/import", tags=["imports"])

_UPLOAD_DIR = "uploads"
_UNC_PREFIXES = ("\\\\", "//")
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DOTS = re.compile(r"\.{2,}")
_UPLOAD_SUFFIX_RE = re.compile(r"-\d{8}-\d{6}-[0-9a-f]{8}$")


class PreviewBody(BaseModel):
    path: str


class CommitBody(BaseModel):
    path: str
    mapping: dict[str, str]
    contact_id: int | None = None
    contact_name: str | None = None
    new_contact: bool = False


def _uploads_root() -> Path:
    return Path(os.path.realpath(os.path.abspath(config.data_dir() / _UPLOAD_DIR)))


def _resolve_import_path(raw: str) -> Path:
    """把路径收敛进 data_dir/uploads；越界一律 400。"""
    text = (raw or "").strip().strip('"')
    if not text:
        raise HTTPException(status_code=400, detail="路径不能为空")
    if text.startswith(_UNC_PREFIXES):
        # 先做字符串级拒绝：UNC 落到 realpath/stat 会等 SMB 超时（数十秒）
        raise HTTPException(status_code=400, detail=f"不允许读取网络共享路径：{raw}")
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = _uploads_root() / candidate
    resolved = Path(os.path.realpath(os.path.abspath(candidate)))
    root = _uploads_root()
    if resolved != root and root not in resolved.parents:
        raise HTTPException(
            status_code=400,
            detail=f"不允许读取数据目录之外的路径：{raw}（仅允许 {root} 及其子目录）",
        )
    return resolved


def _clean_stem(name: str) -> str:
    """保留可读原名，只去掉路径分隔符与 Windows 非法字符；空则回退 upload。"""
    stem = _DOTS.sub("", _BAD_CHARS.sub("", Path(name).stem)).strip(" .")
    return stem[:40] or "upload"


def _display_stem(path: Path) -> str:
    """uploads 下落盘名形如「原名-20260101-120000-ab12cd34.csv」，反推原名。"""
    try:
        in_uploads = os.path.realpath(str(path.parent)) == str(_uploads_root())
    except OSError:
        in_uploads = False
    if in_uploads:
        return _UPLOAD_SUFFIX_RE.sub("", path.stem) or path.stem
    return path.stem


def _importer_for(path_str: str):
    path = _resolve_import_path(path_str)
    if not path.exists():
        raise HTTPException(status_code=400, detail=f"找不到文件：{path_str}")
    if not path.is_file():
        raise HTTPException(status_code=400, detail=f"不是文件：{path_str}")
    importer = detect_importer(path)
    if importer is None:
        raise HTTPException(status_code=400, detail=f"不支持的文件格式：{path.suffix}")
    return path, importer


ENCODING_ERROR = "无法识别文件编码，请另存为 UTF-8 或 GBK 后重试"


@router.post("/preview")
def preview(body: PreviewBody):
    path, importer = _importer_for(body.path)
    try:
        data = importer.preview(path)
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail=ENCODING_ERROR) from exc
    return {
        "kind": data.kind,
        "total_rows": data.total_rows,
        "sample": [row.__dict__ for row in data.sample],
        "mapping": data.mapping,
        "contact_guess": _display_stem(path),
        "warnings": data.warnings,
        "columns": data.columns,
    }


UPLOAD_LIMIT = 20 * 1024 * 1024


@router.post("/upload")
async def upload(request: Request, name: str = "upload.csv"):
    """把用户选的文件落到本机临时目录，返回绝对路径供预览/导入复用。"""
    suffix = Path(name).suffix.lower()
    if suffix not in UPLOAD_SUFFIXES:
        allowed = " / ".join(sorted(item.lstrip(".") for item in UPLOAD_SUFFIXES))
        raise HTTPException(status_code=400, detail=f"只支持 {allowed} 文件")
    data = await request.body()
    if len(data) > UPLOAD_LIMIT:
        raise HTTPException(status_code=400, detail="文件超过 20MB，请先拆分")
    target_dir = config.data_dir() / "uploads"
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = (
        f"{_clean_stem(name)}-{datetime.now():%Y%m%d-%H%M%S}"
        f"-{uuid.uuid4().hex[:8]}{suffix}"
    )
    target = target_dir / safe_name
    target.write_bytes(data)
    return {
        "path": str(target),
        "name": name,
        # 与落盘名 / 预览 contact_guess / 提交缺省名同源，避免同一文件出现两个名字
        "stem": _clean_stem(name),
        "size": len(data),
    }


@router.post("/commit")
def commit(body: CommitBody, conn: sqlite3.Connection = Depends(get_conn)):
    path, importer = _importer_for(body.path)
    try:
        rows = importer.parse(path, body.mapping)
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail=ENCODING_ERROR) from exc

    created_contact = False
    ambiguous = False
    contact_id = body.contact_id
    if contact_id is not None and rc.get_contact(conn, contact_id) is None:
        raise HTTPException(status_code=400, detail=f"联系人不存在：{contact_id}")
    if contact_id is None:
        name = (body.contact_name or _display_stem(path)).strip()
        found = rc.find_contact(conn, name)
        if found is not None and not body.new_contact:
            contact_id = found
            ambiguous = True
        else:
            contact_id = rc.create_contact(conn, name)
            created_contact = True

    source_id = rs.get_or_create_source(conn, importer.kind, str(path))
    started = datetime.now().isoformat(timespec="seconds")
    inserted, skipped = rm.insert_messages(
        conn, contact_id, source_id, [(r.ts, r.sender, r.text) for r in rows]
    )
    conn.execute(
        "insert into import_runs(source_id, started_at, finished_at, inserted, skipped)"
        " values (?, ?, ?, ?, ?)",
        (source_id, started, datetime.now().isoformat(timespec="seconds"), inserted, skipped),
    )
    conn.commit()
    rfu.refresh_last_contact(conn, contact_id)
    return {
        "source_id": source_id,
        "contact_id": contact_id,
        "created_contact": created_contact,
        "ambiguous_existing": ambiguous,
        "inserted": inserted,
        "skipped": skipped,
    }