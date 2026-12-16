"""Клиент Yandex AI Studio (YandexGPT).

Документация: https://aistudio.yandex.ru/ru/docs/ai-studio/concepts/generation/models
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx

from devops_agent.llm.base import LLMError, Message

COMPLETION_URL = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"


class YandexGPTClient:
    name = "yandex"

    def __init__(
        self,
        api_key: str,
        folder_id: str,
        *,
        model: str = "yandexgpt-5-pro",
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
    ):
        if not api_key or not folder_id:
            raise ValueError("Yandex API key and folder_id are required")
        self._api_key = api_key
        self._folder_id = folder_id
        self.model = model
        self._timeout = timeout
        self._transport = transport

    def complete(
        self,
        messages: Sequence[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> str:
        body: dict[str, Any] = {
            "modelUri": f"gpt://{self._folder_id}/{self.model}/latest",
            "completionOptions": {
                "stream": False,
                "temperature": temperature,
                "maxTokens": str(max_tokens),
            },
            "messages": [
                {"role": "assistant" if m.role == "assistant" else m.role, "text": m.content}
                for m in messages
            ],
        }
        headers = {
            "Authorization": f"Api-Key {self._api_key}",
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
            response = client.post(COMPLETION_URL, headers=headers, json=body)
        if response.status_code >= 400:
            raise LLMError(f"YandexGPT completion failed: HTTP {response.status_code}")
        try:
            return str(response.json()["result"]["alternatives"][0]["message"]["text"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError("unexpected YandexGPT response shape") from exc
