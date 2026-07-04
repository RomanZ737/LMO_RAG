"""
LM Studio HTTP client (Chat Completions).
"""

import httpx
from typing import List, Dict, Optional

from app.core.config import settings


class LMStudioClient:
    def __init__(self, base_url: str = settings.LMSTUDIO_URL):
        self.base_url = base_url
        self.client = httpx.Client(timeout=120.0)

    def chat_complete(
        self,
        messages: List[Dict[str, str]],
        model: str,
        temperature: float = settings.METADATA_TEMPERATURE,
        max_tokens: int = 400,
        stop: Optional[List[str]] = None,
    ) -> str:
        """Отправляет запрос в чат-режиме и возвращает текст ответа."""
        url = f"{self.base_url}/v1/chat/completions"
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stop": stop or [],
        }
        try:
            response = self.client.post(url, json=payload)
            response.raise_for_status()
            data = response.json()
            return data["choices"][0]["message"]["content"].strip()
        except Exception as e:
            print(f"LM Studio error: {e}")
            if hasattr(e, 'response') and e.response is not None:
                print(f"Response body: {e.response.text}")
            return ""

    def close(self):
        self.client.close()