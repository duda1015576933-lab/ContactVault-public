from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.audio import asr

router = APIRouter(prefix="/api/audio", tags=["audio"])


class TranscribeBody(BaseModel):
    path: str
    model_size: str = "small"


@router.post("/transcribe")
def transcribe(body: TranscribeBody):
    try:
        return asr.transcribe(body.path, model_size=body.model_size)
    except asr.AudioError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc