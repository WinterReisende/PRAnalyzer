import os
import json
import re
import asyncio
from typing import Dict, List, Type, TypeVar, Any, Optional

from openai import AsyncOpenAI
from pydantic import BaseModel

T = TypeVar('T', bound=BaseModel)


def _strip_markdown_fences(content: str) -> str:
    content = content.strip()
    if content.startswith("```json"):
        content = content[7:]
    elif content.startswith("```"):
        content = content[3:]
    if content.endswith("```"):
        content = content[:-3]
    return content.strip()


def _sanitize_json(content: str) -> str:
    sanitized = []
    for ch in content:
        code = ord(ch)
        if code < 0x20 and code not in (0x09, 0x0A, 0x0D):
            sanitized.append(f'\\u{code:04x}')
        else:
            sanitized.append(ch)
    return ''.join(sanitized)


def _parse_json_robust(content: str):
    content = _strip_markdown_fences(content)
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass
    sanitized = _sanitize_json(content)
    try:
        return json.loads(sanitized)
    except json.JSONDecodeError:
        pass
    raise json.JSONDecodeError(
        "All repair strategies failed for content",
        sanitized, len(sanitized) - 1
    )


PROVIDER_CONFIGS = {
    "deepseek": {
        "name": "deepseek",
        "base_url": "https://api.deepseek.com",
        "api_key_env": "DEEPSEEK_API_KEY",
        "default_key": "sk-xxxx",
        "thinking_body": {"thinking": {"type": "enabled"}},
    },
    "qwen": {
        "name": "qwen",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "api_key_env": "DASHSCOPE_API_KEY",
        "default_key": "sk-xxxx",
        "thinking_body": {"enable_thinking": True},
    },
    "openai": {
        "name": "openai",
        "base_url": None,
        "api_key_env": "OPENAI_API_KEY",
        "default_key": None,
        "thinking_body": None,
    },
}


def _detect_provider(model: str) -> dict:
    lower = model.lower()
    for prefix, config in PROVIDER_CONFIGS.items():
        if lower.startswith(prefix):
            return config
    for prefix in ("deepseek", "qwen"):
        if prefix in lower:
            return PROVIDER_CONFIGS[prefix]
    return PROVIDER_CONFIGS["openai"]


class AsyncOpenAIClient:
    def __init__(self, model: str = "deepseek-v4-pro", api_key: Optional[str] = None, base_url: Optional[str] = None) -> None:
        self.model = model
        provider = _detect_provider(model)
        resolved_key = api_key or os.environ.get(provider["api_key_env"]) or provider["default_key"]
        resolved_url = base_url if base_url is not None else provider["base_url"]
        if resolved_url:
            self._client = AsyncOpenAI(api_key=resolved_key, base_url=resolved_url)
        else:
            self._client = AsyncOpenAI(api_key=resolved_key)
        self._thinking_body = provider["thinking_body"]
        self._provider_name = provider["name"]
        self.total_calls = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_reasoning_tokens = 0
        self.usage_history = []

    def _track_usage(self, response):
        self.total_calls += 1
        if hasattr(response, "usage") and response.usage:
            self.total_prompt_tokens += response.usage.prompt_tokens
            self.total_completion_tokens += response.usage.completion_tokens
            reasoning = 0
            if hasattr(response.usage, "completion_tokens_details") and response.usage.completion_tokens_details:
                if hasattr(response.usage.completion_tokens_details, "reasoning_tokens"):
                    reasoning = response.usage.completion_tokens_details.reasoning_tokens
            self.total_reasoning_tokens += reasoning
            self.usage_history.append({
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens,
                "reasoning_tokens": reasoning,
                "total_tokens": response.usage.total_tokens,
            })

    @property
    def provider(self) -> str:
        return self._provider_name

    @property
    def stats(self) -> dict:
        return {
            "total_calls": self.total_calls,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_reasoning_tokens": self.total_reasoning_tokens,
            "total_tokens": self.total_prompt_tokens + self.total_completion_tokens + self.total_reasoning_tokens,
            "usage_history": self.usage_history,
            "model": self.model,
            "provider": self._provider_name,
        }

    async def chat(self, messages: List[Dict[str, str]], temperature: float = 0.7,
                   max_tokens: int = 12000, max_retries: int = 3,
                   response_format: dict = None) -> str:
        extra_body = self._thinking_body if self._thinking_body is not None else {}
        attempt = 0
        while attempt < max_retries:
            try:
                kwargs = dict(model=self.model, messages=messages, max_tokens=max_tokens,
                              temperature=temperature, extra_body=extra_body)
                if response_format is not None:
                    kwargs["response_format"] = response_format
                response = await self._client.chat.completions.create(**kwargs)
                content = response.choices[0].message.content or ""
                self._track_usage(response)
                return content
            except Exception as e:
                print(f"[AsyncOpenAIClient chat] Error: {e}. Retrying ({attempt + 1}/{max_retries})...")
                attempt += 1
                if attempt >= max_retries:
                    raise
                await asyncio.sleep(4 ** attempt)

    async def call_json(self, messages: List[Dict[str, str]], schema: Type[T], max_retries: int = 3, temperature: float = 0.7, max_tokens: int = 10000) -> T:
        extra_body = self._thinking_body if self._thinking_body is not None else {}
        attempt = 0
        while attempt < max_retries:
            try:
                response = await self._client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    response_format={"type": "json_object"},
                    extra_body=extra_body,
                )
                content = response.choices[0].message.content
                if not content:
                    raise ValueError("API returned empty content — retrying.")
                data = _parse_json_robust(content)
                self._track_usage(response)
                return schema(**data)
            except Exception as e:
                print(f"[AsyncOpenAIClient] Request failed: {e}. Retrying ({attempt + 1}/{max_retries})...")
                attempt += 1
                if attempt >= max_retries:
                    raise Exception(f"Failed to generate structured data after {max_retries} attempts. Last error: {e}")
                await asyncio.sleep(4 ** attempt)
