from __future__ import annotations

import sqlite3

from app.extract.provider import CloudProvider, ExtractionError, LlmProvider, OllamaProvider
from app.repo import settings as rs

KIND_OLLAMA = "ollama"
KIND_CLOUD = "cloud"

SETTING_KIND = "model_kind"
SETTING_BASE = "cloud_base_url"
SETTING_MODEL = "cloud_model"
SETTING_OLLAMA_MODEL = "ollama_model"
SECRET_CLOUD_KEY = "cloud_key"

DEFAULT_CLOUD_BASE = "https://api.deepseek.com/v1"
DEFAULT_CLOUD_MODEL = "deepseek-chat"
DEFAULT_OLLAMA_MODEL = "qwen2.5:7b"

_OVERRIDE = None

PRESETS = [
    {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    {
        "label": "通义千问（百炼）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
    },
    {
        "label": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-flash",
    },
    {
        "label": "Moonshot Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
    },
    {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
]


def read_config(conn: sqlite3.Connection) -> dict:
    """返回不含明文 Key 的配置快照，供接口与界面使用。"""
    kind = rs.get_setting(conn, SETTING_KIND) or ""
    base = rs.get_setting(conn, SETTING_BASE) or DEFAULT_CLOUD_BASE
    model = rs.get_setting(conn, SETTING_MODEL) or DEFAULT_CLOUD_MODEL
    ollama_model = rs.get_setting(conn, SETTING_OLLAMA_MODEL) or DEFAULT_OLLAMA_MODEL
    has_key = bool(rs.get_secret(conn, SECRET_CLOUD_KEY))
    if not kind:
        kind = KIND_CLOUD if has_key else KIND_OLLAMA
    return {
        "kind": kind,
        "base_url": base,
        "model": model,
        "ollama_model": ollama_model,
        "has_key": has_key,
    }


def save_config(
    conn: sqlite3.Connection,
    kind: str,
    base_url: str | None,
    model: str | None,
    ollama_model: str | None,
    api_key: str | None,
) -> dict:
    if kind not in (KIND_OLLAMA, KIND_CLOUD):
        raise ExtractionError("模型来源只能是 ollama 或 cloud")
    rs.set_setting(conn, SETTING_KIND, kind)
    if base_url is not None:
        rs.set_setting(conn, SETTING_BASE, base_url.strip() or DEFAULT_CLOUD_BASE)
    if model is not None:
        rs.set_setting(conn, SETTING_MODEL, model.strip() or DEFAULT_CLOUD_MODEL)
    if ollama_model is not None:
        rs.set_setting(
            conn, SETTING_OLLAMA_MODEL, ollama_model.strip() or DEFAULT_OLLAMA_MODEL
        )
    if api_key:  # 空字符串视为「不修改」，避免误清空
        rs.set_secret(conn, SECRET_CLOUD_KEY, api_key.strip())
    return read_config(conn)


def build_cloud(conn: sqlite3.Connection) -> CloudProvider:
    key = rs.get_secret(conn, SECRET_CLOUD_KEY)
    if not key:
        raise ExtractionError("还没有填云端 API Key，请先到「设置」里填好并测试")
    cfg = read_config(conn)
    return CloudProvider(cfg["base_url"], cfg["model"], key)


def set_override(provider) -> None:
    global _OVERRIDE
    _OVERRIDE = provider


def build_local(conn: sqlite3.Connection, probe: bool = True) -> LlmProvider:
    cfg = read_config(conn)
    provider = OllamaProvider(model=cfg["ollama_model"])
    if probe and not provider.healthy():
        raise ExtractionError(
            "没找到本地模型服务（Ollama），请先启动 Ollama 并下载模型，或改用云端 Key"
        )
    return provider


def build_choice(conn: sqlite3.Connection, choice: str | None = None) -> LlmProvider:
    """choice 为空时按设置走；local/cloud 让用户单次覆盖。"""
    if _OVERRIDE is not None:
        return _OVERRIDE
    if choice == KIND_CLOUD:
        return build_cloud(conn)
    if choice == KIND_OLLAMA:
        return build_local(conn)
    return build_provider(conn)


def build_provider(conn: sqlite3.Connection, probe: bool = True) -> LlmProvider:
    if _OVERRIDE is not None:
        return _OVERRIDE
    cfg = read_config(conn)
    if cfg["kind"] == KIND_CLOUD:
        return build_cloud(conn)
    provider = OllamaProvider(model=cfg["ollama_model"])
    if probe and not provider.healthy():
        raise ExtractionError(
            "没找到本地模型服务（Ollama），请先启动 Ollama 并下载模型，或到「设置」改用云端 Key"
        )
    return provider