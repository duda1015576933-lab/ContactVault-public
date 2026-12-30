from __future__ import annotations

import json
import re
import time
from typing import Protocol

import httpx

from app.extract.fields import field_hints, prompt_fields


class ExtractionError(Exception):
    pass


def _post_with_retry(url: str, **kwargs):
    """连接失败/限流/5xx 自动重试两次，避免一次抖动就整段失败。"""
    last: Exception | None = None
    for attempt in range(3):
        try:
            resp = httpx.post(url, **kwargs)
        except httpx.TimeoutException:
            # 超时通常意味着模型在长输出里打转，重试只会把等待翻三倍
            raise
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))
            continue
        if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
            time.sleep(2.0 * (attempt + 1))
            continue
        return resp
    raise last or RuntimeError("请求失败")


class LlmProvider(Protocol):
    name: str

    def complete(self, system: str, user: str) -> str: ...


def build_system_prompt(include_soft: bool = True) -> str:
    soft_rule = (
        "喜好必须细分到感官、审美、物质、社交、知识、活动、价值这七类之一，"
        "不要输出笼统的「爱好」；一条消息里同时提到几类就分别输出几条。"
        "喜好只抽长期稳定的偏好；对某件具体东西的一次性评价（如「这个封面好丑」「今天想吃炸鸡」）不要抽。"
        if include_soft
        else "本次只抽取客观档案、家庭、身体忌口、相处注意事项与近期动态，不要输出泛泛喜好或生活偏好。"
    )
    return (
        "你是信息抽取器。只输出一个 JSON 对象，形状固定为 "
        '{"items": [{"field": 字段, "value": 事实值, "quote": 原文片段, "confidence": 0到1的数}]}。'
        "不要输出解释或其他键。"
        "field 必须从下列字段里选，先判断属于哪个大模块再落字段："
        f"{prompt_fields(include_soft)}。"
        f"字段口径参考：{field_hints(include_soft)}。"
        f"{soft_rule}"
        "近况（正在忙的事、近期计划、健康状况）只抽对方明确说出的当前状态，"
        "并尽量把时间点写进 value（如「下周去重庆」）。"
        "只抽「对方:」开头的消息里说出的内容；「我:」开头的行只作上下文，"
        "不要把「我」自己的城市、职业、健康、喜好记到对方头上。"
        "若「我:」提出具体问题，而「对方:」在紧随其后的消息里直接给出明确回答（如地点、职业、计划、忌口等），"
        "可结合上文提问理解含义并提取事实，但 quote 仍必须逐字摘自「对方:」的那条消息。"
        "若输入包含【上文参考】区块，仅供理解语境，严禁从中抽取或引用原文。"
        "若输入包含【已知档案】区块，已有且未变化的内容不要重复输出；仅输出新增、变更或更具体的事实。"
        "对方消息里的「你」指的是我：像「你要去练车么」「你继续改一下」这种询问、要求、"
        "对「你」的描述，都不是对方的事实，不要抽。只有对方用「我/我的」主动陈述或直接回答我提问时才可记。"
        "疑问句、假设、玩笑、广告群发、服务号通知都不要抽。"
        "value 是给人看的结论，控制在 20 字以内，不要复述推理过程，"
        "不确定的地方宁可降低 confidence 也不要长篇解释。"
        "quote 必须逐字复制用户给的聊天原文（含标点），不得改写或拼接；找不到原句就不要输出该条。"
        '只抽取明确的事实，不推测。没有可抽的就输出 {"items": []}。'
        "每次最多输出 8 条，优先最稳定、最具体的事实；宁可少抽，不要重复或猜测。"
    )


SYSTEM_PROMPT = build_system_prompt(True)


OLLAMA_PROBE_TIMEOUT = 0.8


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str = "http://127.0.0.1:11434", model: str = "qwen2.5:7b"):
        self.base_url = base_url.rstrip("/")
        self.model = model

    def healthy(self) -> bool:
        for _ in range(2):
            try:
                resp = httpx.get(
                    f"{self.base_url}/api/tags", timeout=OLLAMA_PROBE_TIMEOUT, trust_env=False
                )
                return resp.status_code == 200
            except Exception:  # noqa: BLE001
                continue
        return False

    def list_models(self) -> list[str]:
        try:
            resp = httpx.get(
                f"{self.base_url}/api/tags", timeout=OLLAMA_PROBE_TIMEOUT, trust_env=False
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception:  # noqa: BLE001
            return []
        names = []
        for item in data.get("models", []) if isinstance(data, dict) else []:
            name = item.get("name") or item.get("model")
            if name:
                names.append(str(name))
        return sorted(set(names))

    def complete(self, system: str, user: str) -> str:
        payload = {
            "model": self.model,
            "stream": False,
            "format": "json",
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "options": {"temperature": 0.1, "num_ctx": 8192},
            # 批量抽取时别让模型被卸载，否则每段都要重新加载
            "keep_alive": "30m",
        }
        try:
            resp = _post_with_retry(
                f"{self.base_url}/api/chat", json=payload, timeout=240.0, trust_env=False
            )
        except httpx.TimeoutException as exc:
            raise ExtractionError(
                "本地模型 4 分钟没有返回，已停止这一段；建议改用云端，或缩小单次历史范围"
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise ExtractionError("连不上本地模型服务，请先启动 Ollama 或配置云端 Key") from exc
        if resp.status_code != 200:
            raise ExtractionError(f"本地模型返回 {resp.status_code}，请确认模型 {self.model} 已下载")
        data = resp.json()
        return data.get("message", {}).get("content", "")


class CloudProvider:
    """OpenAI 兼容接口（DeepSeek、通义、智谱、Moonshot 等均可）。"""

    name = "cloud"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        timeout: float = 180.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    def complete(self, system: str, user: str) -> str:
        payload = {
            "model": self.model,
            "stream": False,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        try:
            resp = _post_with_retry(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=headers,
                timeout=self.timeout,
                trust_env=False,
            )
        except Exception as exc:  # noqa: BLE001
            raise ExtractionError("连不上云端模型服务，请检查网络或接口地址") from exc
        if resp.status_code in (401, 403):
            raise ExtractionError(f"Key 无效或没有权限（HTTP {resp.status_code}）")
        if resp.status_code == 429:
            raise ExtractionError("云端接口限流或额度用尽，请稍后再试")
        if resp.status_code == 404:
            raise ExtractionError(f"接口地址或模型 {self.model} 不存在（HTTP 404）")
        if resp.status_code != 200:
            raise ExtractionError(f"云端模型返回 HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise ExtractionError("云端返回的不是 JSON") from exc
        choices = data.get("choices") or []
        if not choices:
            raise ExtractionError("云端返回里没有 choices，请确认用的是对话补全接口")
        return choices[0].get("message", {}).get("content", "") or ""


_LIST_KEYS = ("items", "facts", "data", "content", "result", "list", "数组")


VERIFY_SYSTEM_PROMPT = (
    "你是事实复核器。用户会给出若干条候选事实，每条都带原文和前后对话。"
    "只判断：这段对话是否足以支持该候选事实。"
    "规则："
    "1. 只看「对方」这一侧的信息；对话里的「我」是聊天对象本人。"
    "2. 对方说「你…」是在说聊天对象，不是说自己，不能据此给对方建档。"
    "3. 玩笑、玩梗、翻译、角色扮演、临时昵称、一次性评价，都不算稳定事实。"
    "4. 反话、假设、疑问、广告、服务号通知，不算事实。"
    "5. 必须结合上下文判断，不能只看被引用的那一句。"
    "6. 若对方是在直接回答「我」的提问且语境清晰，属于有效事实，应保留。"
    "只输出 JSON：{\"keep\": [保留的候选编号]}。不要输出理由或其他键。"
)


def parse_keep(raw: str) -> set[int]:
    text = raw.strip().lstrip("\ufeff")
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    data = json.loads(re.sub(r",\s*([}\]])", r"\1", text))
    if not isinstance(data, dict) or not isinstance(data.get("keep"), list):
        raise ExtractionError("复核结果不是合法 JSON")
    return {int(value) for value in data["keep"] if str(value).lstrip("-").isdigit()}


def parse_items(raw: str) -> list[dict]:
    text = raw.strip().lstrip("\ufeff")
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    # 模型有时会在 JSON 前后加一句解释；截取最外层对象/数组再解析
    candidates = [text]
    start_obj, end_obj = text.find("{"), text.rfind("}")
    start_arr, end_arr = text.find("["), text.rfind("]")
    if start_obj >= 0 and end_obj > start_obj:
        candidates.append(text[start_obj : end_obj + 1])
    if start_arr >= 0 and end_arr > start_arr:
        candidates.append(text[start_arr : end_arr + 1])
    data = None
    last_error: Exception | None = None
    for candidate in candidates:
        for repaired in (candidate, re.sub(r",\s*([}\]])", r"\1", candidate)):
            try:
                data = json.loads(repaired)
                break
            except json.JSONDecodeError as exc:
                last_error = exc
        if data is not None:
            break
    if data is None:
        raise ExtractionError("模型输出不是合法 JSON，已自动修复一次仍失败，请重试或换模型") from last_error
    if isinstance(data, dict):
        # json_object 模式下模型可能把数组包在 {"items": [...]} 或 {"content": [...]}
        if "field" in data:
            data = [data]
        else:
            picked = next(
                (
                    data[key]
                    for key in _LIST_KEYS
                    if isinstance(data.get(key), list)
                ),
                None,
            )
            if picked is None:
                lists = [value for value in data.values() if isinstance(value, list)]
                picked = lists[0] if lists else None
            if picked is None:
                raise ExtractionError("模型输出格式不正确，期望 items 数组")
            data = picked
    if not isinstance(data, list):
        raise ExtractionError("模型输出格式不正确，期望 JSON 数组")
    return [item for item in data if isinstance(item, dict)]