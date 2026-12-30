from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app import config
from app.api.imports import _clean_stem, _resolve_import_path
from app.audio import asr

router = APIRouter(prefix="/api/audio", tags=["audio"])

AUDIO_UPLOAD_LIMIT = 50 * 1024 * 1024


class TranscribeBody(BaseModel):
    path: str
    model_size: str = "small"


@router.post("/upload")
async def upload_audio(request: Request, name: str = "audio.wav"):
    """将用户选择的录音落盘到 data_dir/uploads/audio，返回白名单内路径供转写。"""
    suffix = Path(name).suffix.lower()
    if suffix not in asr.SUPPORTED:
        allowed = " / ".join(sorted(item.lstrip(".") for item in asr.SUPPORTED))
        raise HTTPException(status_code=400, detail=f"只支持 {allowed} 音频文件")
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="音频文件是空的")
    if len(data) > AUDIO_UPLOAD_LIMIT:
        raise HTTPException(status_code=400, detail="音频文件超过 50MB，请先压缩或剪裁")
    target_dir = config.data_dir() / "uploads" / "audio"
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = (
        f"{_clean_stem(name)}-{datetime.now():%Y%m%d-%H%M%S}"
        f"-{uuid.uuid4().hex[:8]}{suffix}"
    )
    target = target_dir / safe_name
    target.write_bytes(data)
    return {"path": str(target), "name": name, "size": len(data)}


@router.post("/transcribe")
def transcribe(body: TranscribeBody):
    safe_path = _resolve_import_path(body.path)
    try:
        return asr.transcribe(safe_path, model_size=body.model_size)
    except asr.AudioError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc