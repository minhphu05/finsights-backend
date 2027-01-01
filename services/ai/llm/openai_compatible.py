from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx


@dataclass(frozen=True)
class Completion:
    content: str
    tool_calls: list[dict[str, Any]]
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None


class OpenAICompatibleClient:
    """Small, model-agnostic client for DeepSeek and OpenAI chat-completions APIs."""

    def __init__(self, base_url: str, api_key: str, model: str, timeout_seconds: int,
                 max_output_tokens: int):
        self.endpoint = base_url.rstrip("/") + "/chat/completions"
        self.deepseek = urlparse(base_url).hostname == "api.deepseek.com"
        self.api_key = api_key
        self.model = model
        self.max_output_tokens = max_output_tokens
        self.timeout = httpx.Timeout(float(timeout_seconds), connect=5.0)

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Completion:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": self.max_output_tokens,
            "temperature": 0.2,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if self.deepseek:
            # Disable reasoning mode for predictable, inexpensive tool rounds. DeepSeek
            # requires reasoning_content to be replayed when reasoning is enabled.
            payload["thinking"] = {"type": "disabled"}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                self.endpoint,
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            response.raise_for_status()
        try:
            result = response.json()
            choice = result["choices"][0]
            message = choice["message"]
            usage = result.get("usage", {})
            calls = message.get("tool_calls") or []
            return Completion(
                content=str(message.get("content") or ""),
                tool_calls=calls,
                model=str(result.get("model") or self.model),
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
            )
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("LLM provider returned an invalid chat completion") from exc
