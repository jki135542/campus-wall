"""模型调用封装：OpenAI 兼容接口 + 重试 + 兜底模型 + JSON 提取。

支持 DeepSeek / 通义 / 智谱 / Moonshot / 混元 / 本地 Ollama 等任何 OpenAI 兼容端点。
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

import config

log = logging.getLogger("campus.llm")


class LLMError(RuntimeError):
    pass


def _extract_json(text: str) -> Any:
    """从模型输出里挖出 JSON。容忍 ```json 包裹、前后废话。"""
    text = text.strip()
    if not text:
        raise LLMError("模型返回空内容")

    # 去掉代码围栏
    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 找第一个 { 或 [ 到最后一个配对括号
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        end = text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                continue

    raise LLMError(f"无法从模型输出解析 JSON：{text[:200]}")


async def _post_chat(base_url: str, api_key: str, model: str, messages: list[dict],
                     json_mode: bool = True) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": config.LLM_MAX_TOKENS,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    async with httpx.AsyncClient(timeout=config.LLM_TIMEOUT) as client:
        resp = await client.post(url, headers=headers, json=body)
        if resp.status_code >= 400:
            # 有些兼容端点不支持 response_format，退回到纯提示词约束
            if json_mode and resp.status_code == 400:
                return await _post_chat(base_url, api_key, model, messages, json_mode=False)
            raise LLMError(f"HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
    try:
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            raise LLMError("模型输出被 max_tokens 截断，JSON 不完整")
        return choice["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"响应结构异常：{str(data)[:300]}") from exc


async def chat_json(system: str, user: str) -> dict:
    """调用模型并返回解析后的 JSON 对象。失败时依次尝试重试与兜底模型。"""
    if not config.llm_configured():
        raise LLMError("模型未配置")

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

    attempts: list[tuple[str, str, str]] = [
        (config.LLM_BASE_URL, config.LLM_API_KEY, config.LLM_MODEL)
    ]
    if config.fallback_configured():
        attempts.append(
            (config.LLM_FALLBACK_BASE_URL, config.LLM_FALLBACK_API_KEY, config.LLM_FALLBACK_MODEL)
        )

    last_err: Exception | None = None
    for base_url, api_key, model in attempts:
        for attempt in range(config.LLM_RETRIES + 1):
            try:
                raw = await _post_chat(base_url, api_key, model, messages, json_mode=True)
                parsed = _extract_json(raw)
                if not isinstance(parsed, dict):
                    raise LLMError("模型返回的不是 JSON 对象")
                return parsed
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                log.warning("模型调用失败 (%s 第%d次): %s", model, attempt + 1, exc)
    raise LLMError(f"模型调用全部失败：{last_err}")


async def chat_text(system: str, user: str) -> str:
    """调用模型返回纯文本（用于对方视角补全等段落）。"""
    if not config.llm_configured():
        raise LLMError("模型未配置")
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    return (await _post_chat(config.LLM_BASE_URL, config.LLM_API_KEY, config.LLM_MODEL,
                             messages, json_mode=False)).strip()
