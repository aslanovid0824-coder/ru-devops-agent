"""Клиент GigaChat API (Sber).

Документация: https://developers.sber.ru/docs/ru/gigachat/api/overview
Клиент не логирует токены и содержимое промптов на уровне INFO.
"""

from __future__ import annotations

import base64
import time
from collections.abc import Sequence
from typing import Any
from uuid import uuid4

import httpx

from devops_agent.llm.base import LLMError, Message

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"


class GigaChatClient:
    name = "gigachat"

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        scope: str = "GIGACHAT_API_PERS",
        model: str = "GigaChat-2-Max",
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
    ):
        if not client_id or not client_secret:
            raise ValueError("GigaChat client_id and client_secret are required")
        self._credentials = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
        self._scope = scope
        self.model = model
        self._timeout = timeout
        self._transport = transport
        self._token: str | None = None
        self._token_expires_at = 0.0

    def _get_token(self) -> str:
        if self._token and time.time() < self._token_expires_at - 30:
            return self._token
        headers = {
            "Authorization": f"Basic {self._credentials}",
            "RqUID": str(uuid4()),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }
        with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
            response = client.post(OAUTH_URL, headers=headers, data={"scope": self._scope})
        if response.status_code >= 400:
            raise LLMError(f"GigaChat OAuth failed: HTTP {response.status_code}")
        payload = response.json()
        token = payload.get("access_token")
        if not token:
            raise LLMError("GigaChat OAuth response has no access_token")
        self._token = str(token)
        expires_at = payload.get("expires_at")
        self._token_expires_at = float(expires_at) / 1000 if expires_at else time.time() + 1800
        return self._token

    def complete(
        self,
        messages: Sequence[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> str:
        token = self._get_token()
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
            response = client.post(CHAT_URL, headers=headers, json=body)
        if response.status_code >= 400:
            raise LLMError(f"GigaChat completion failed: HTTP {response.status_code}")
        try:
            return str(response.json()["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError("unexpected GigaChat response shape") from exc
