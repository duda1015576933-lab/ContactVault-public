from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.contacts import get_conn
from app.extract import factory
from app.extract.provider import ExtractionError, parse_items

router = APIRouter(prefix="/api/settings", tags=["settings"])

TEST_SYSTEM = "你是连通性测试助手，只输出 JSON，不要解释。"
TEST_USER = '只输出 {"items": []}，不要输出别的'


class ModelConfigIn(BaseModel):
    kind: str = Field(description="ollama 或 cloud")
    base_url: str | None = None
    model: str | None = None
    ollama_model: str | None = None
    api_key: str | None = None


@router.get("/model")
def get_model(conn: sqlite3.Connection = Depends(get_conn)):
    cfg = factory.read_config(conn)
    provider = factory.OllamaProvider(model=cfg["ollama_model"])
    ollama_ready = provider.healthy()
    return {
        **cfg,
        "ollama_ready": ollama_ready,
        "ollama_models": provider.list_models() if ollama_ready else [],
        "presets": factory.PRESETS,
    }


@router.put("/model")
def put_model(payload: ModelConfigIn, conn: sqlite3.Connection = Depends(get_conn)):
    try:
        cfg = factory.save_config(
            conn,
            kind=payload.kind,
            base_url=payload.base_url,
            model=payload.model,
            ollama_model=payload.ollama_model,
            api_key=payload.api_key,
        )
    except ExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # 与 GET 保持同一形状：保存后徽章不应退回「未连接」
    provider = factory.OllamaProvider(model=cfg["ollama_model"])
    ready = provider.healthy()
    return {
        **cfg,
        "ollama_ready": ready,
        "ollama_models": provider.list_models() if ready else [],
        "presets": factory.PRESETS,
    }


@router.post("/model/test")
def test_model(conn: sqlite3.Connection = Depends(get_conn)):
    try:
        provider = factory.build_provider(conn, probe=True)
        raw = (provider.complete(TEST_SYSTEM, TEST_USER) or "").strip()
        if not raw:
            raise ExtractionError("模型没有返回内容")
        # 连通性以「有没有响应」为准，本地小模型不一定严格守 JSON 形状
        if not (raw.startswith("{") or raw.startswith("[")):
            try:
                parse_items(raw)
            except ExtractionError as exc:
                raise ExtractionError(f"模型有响应但格式异常：{raw[:60]}") from exc
    except ExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "provider": provider.name,
        "model": getattr(provider, "model", ""),
    }