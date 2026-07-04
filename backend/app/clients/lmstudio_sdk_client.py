"""
LM Studio client using official SDK.
Поддерживает загрузку модели с заданным контекстом (однократно).
"""

import lmstudio as lms
from typing import List, Dict, Optional

from app.core.config import settings


class LMStudioSDKClient:
    def __init__(self):
        host_port = settings.LMSTUDIO_URL.replace("http://", "")
        self.client = lms.Client(host_port)
        self.context_length = settings.METADATA_MAX_CONTEXT_TOKENS
        # Кеш загруженных моделей (model_key -> instance)
        self._loaded_models = {}

    def _get_or_load_model(self, model_key: str):
        """Возвращает уже загруженную модель или загружает новую (один раз)."""
        if model_key in self._loaded_models:
            return self._loaded_models[model_key]

        # Пытаемся получить уже загруженную в LM Studio модель
        try:
            existing_model = self.client.llm.get_model(model_key)
            if existing_model:
                print(f"✅ Используем уже загруженную модель: {model_key}")
                self._loaded_models[model_key] = existing_model
                return existing_model
        except Exception:
            pass

        # Загружаем новую модель с нужным контекстом
        print(f"🚀 Загружаем модель {model_key} с контекстом {self.context_length}...")
        config = {"contextLength": self.context_length}
        try:
            model = self.client.llm.load_new_instance(model_key, config=config)
            self._loaded_models[model_key] = model
            return model
        except Exception as e:
            print(f"❌ Ошибка загрузки модели: {e}")
            raise

    def unload_model(self, model_key: str) -> None:
        """Выгружает модель из памяти LM Studio."""
        try:
            if model_key in self._loaded_models:
                self.client.llm.unload(model_key)
                del self._loaded_models[model_key]
                print(f"🟢 Модель {model_key} выгружена из памяти")
        except Exception as e:
            print(f"⚠️ Ошибка при выгрузке модели {model_key}: {e}")

    def chat_complete(
        self,
        messages: List[Dict[str, str]],
        model: str,
        temperature: float = settings.METADATA_TEMPERATURE,
        max_tokens: int = 400,
        stop: Optional[List[str]] = None,
    ) -> str:
        """Отправляет запрос в чат-режиме и возвращает текст ответа."""
        llm_model = self._get_or_load_model(model)

        prediction_config = {
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if stop:
            prediction_config["stop"] = stop

        response = llm_model.respond({"messages": messages}, config=prediction_config)

        return response.content.strip()