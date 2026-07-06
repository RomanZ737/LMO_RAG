"""
LM Studio client using official SDK.
Поддерживает загрузку и выгрузку моделей.
"""

import lmstudio as lms
from typing import List, Dict, Optional

from app.core.config import settings


class LMStudioSDKClient:
    def __init__(self):
        host_port = settings.LMSTUDIO_URL.replace("ws://", "").replace("http://", "")
        self.client = lms.Client(host_port)
        self._loaded_models = {}  # {model_key: (instance, context_length)}

    def _get_or_load_model(self, model_key: str, context_length: Optional[int] = None):
        if model_key in self._loaded_models:
            instance, loaded_ctx = self._loaded_models[model_key]
            if context_length is None or loaded_ctx == context_length:
                return instance
            else:
                try:
                    self.client.llm.unload(model_key)
                except:
                    pass
                del self._loaded_models[model_key]

        if context_length is None:
            context_length = settings.METADATA_MAX_CONTEXT_TOKENS

        print(f"🚀 Загружаем модель {model_key} с контекстом {context_length}...")
        config = {"contextLength": context_length}
        try:
            model = self.client.llm.load_new_instance(model_key, config=config)
            self._loaded_models[model_key] = (model, context_length)
            return model
        except Exception as e:
            print(f"❌ Ошибка загрузки модели: {e}")
            raise

    def chat_complete(
        self,
        messages: List[Dict[str, str]],
        model: str,
        temperature: float = settings.METADATA_TEMPERATURE,
        max_tokens: int = 400,
        stop: Optional[List[str]] = None,
        context_length: Optional[int] = None,
    ) -> str:
        llm_model = self._get_or_load_model(model, context_length)
        prediction_config = {
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if stop:
            prediction_config["stop"] = stop

        response = llm_model.respond({"messages": messages}, config=prediction_config)
        return response.content.strip()

    def unload_model(self, model_key: str):
        """Выгружает модель из памяти LM Studio."""
        if model_key in self._loaded_models:
            try:
                self.client.llm.unload(model_key)
                del self._loaded_models[model_key]
                print(f"🟢 Модель {model_key} выгружена из памяти")
            except Exception as e:
                print(f"⚠️ Ошибка при выгрузке модели {model_key}: {e}")

    def close(self):
        self.client.close()