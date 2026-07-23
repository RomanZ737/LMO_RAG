import lmstudio as lms
from typing import List, Dict, Optional, Union
import logging
from app.core.config import settings

logger = logging.getLogger(__name__)

# Глобальный синглтон
_default_client = None

def get_client() -> 'LMStudioSDKClient':
    global _default_client
    if _default_client is None:
        _default_client = LMStudioSDKClient()
    return _default_client


class LMStudioSDKClient:
    def __init__(self):
        host_port = settings.LMSTUDIO_URL.replace("ws://", "").replace("http://", "")
        logger.info(f"Создание клиента LM Studio, подключение к {host_port}")
        self.client = lms.Client(host_port)
        self._loaded_models = {}
        self._session_models = {}
        self._session_active = False
        logger.info("Клиент LM Studio инициализирован")

    def begin_session(self, model_key: str, context_length: int) -> None:
        logger.info(f"➡️ begin_session: model_key='{model_key}', context_length={context_length}")
        if self._session_active:
            logger.warning(f"Сессия уже активна (модель: {list(self._session_models.keys())}). Завершите предыдущую.")
            return

        model = self._get_or_load_model(
            model_key,
            required_context=context_length,
            reload_if_context_mismatch=False
        )
        self._session_models[model_key] = model
        self._session_active = True
        logger.info(f"✅ Сессия начата: модель '{model_key}' загружена с контекстом {context_length}")

    def end_session(self, model_key: str) -> None:
        logger.info(f"➡️ end_session: model_key='{model_key}'")
        if model_key in self._session_models:
            try:
                self.client.llm.unload(model_key)
                if model_key in self._loaded_models:
                    del self._loaded_models[model_key]
                del self._session_models[model_key]
                logger.info(f"✅ Модель '{model_key}' выгружена из сессии и кэша")
            except Exception as e:
                logger.error(f"❌ Ошибка выгрузки модели '{model_key}': {e}")
        else:
            logger.warning(f"Модель '{model_key}' не найдена в сессии")
        self._session_active = False

    def _get_default_context(self, model_key: str) -> int:
        if model_key == settings.AGGREGATION_MODEL:
            return settings.AGGREGATION_MAX_CONTEXT_LIMIT
        else:
            return settings.METADATA_MAX_CONTEXT_TOKENS

    def _get_or_load_model(self, model_key: str, required_context: Optional[int] = None,
                           reload_if_context_mismatch: bool = True):
        logger.debug(
            f"🔍 _get_or_load_model: model='{model_key}', context={required_context}, reload_if_mismatch={reload_if_context_mismatch}")

        # 1. Проверяем сессию (абсолютный приоритет)
        if model_key in self._session_models:
            logger.info(f"📌 Модель '{model_key}' взята из сессии (без проверки контекста)")
            return self._session_models[model_key]

        # 2. Проверяем кэш, но только если либо не требуется перезагрузка, либо контекст достаточен
        if model_key in self._loaded_models:
            cached_model = self._loaded_models[model_key]
            # Получаем текущий контекст из кэша (если есть)
            current_context = None
            try:
                if hasattr(cached_model, 'get_context_length'):
                    current_context = cached_model.get_context_length()
            except:
                pass

            # Если перезагрузка не нужна — используем как есть
            if not reload_if_context_mismatch:
                logger.info(f"📌 Модель '{model_key}' взята из кэша (reload_if_context_mismatch=False)")
                return cached_model

            # Если контекст не требуется или модель без контекста — используем
            if required_context is None:
                logger.info(f"📌 Модель '{model_key}' взята из кэша (required_context=None)")
                return cached_model

            # Проверяем, достаточен ли контекст (с запасом 20%)
            required_with_buffer = int(required_context * 1.2)
            if current_context is not None and current_context >= required_with_buffer:
                logger.info(
                    f"📌 Модель '{model_key}' взята из кэша (контекст достаточен: {current_context} >= {required_with_buffer})")
                return cached_model
            else:
                # Контекст недостаточен — выгружаем из кэша и удаляем
                logger.warning(
                    f"🔄 Контекст кэшированной модели недостаточен ({current_context} < {required_with_buffer}), выгружаем и загружаем заново")
                try:
                    self.client.llm.unload(model_key)
                except Exception as e:
                    logger.warning(f"⚠️ Ошибка при выгрузке модели {model_key}: {e}")
                del self._loaded_models[model_key]

        # 3. Проверяем, загружена ли модель в LM Studio (вне клиента)
        try:
            loaded_models = self.client.llm.list_loaded()
            existing_model = None
            current_context = None

            for model_info in loaded_models:
                key = getattr(model_info, 'key', None)
                if key == model_key:
                    existing_model = model_info
                    if hasattr(model_info, 'get_context_length'):
                        current_context = model_info.get_context_length()
                    break

            if existing_model is not None:
                logger.info(f"📌 Модель '{model_key}' уже загружена в LM Studio с контекстом {current_context}")

                if required_context is None:
                    self._loaded_models[model_key] = existing_model
                    logger.info(f"✅ Используем существующую модель (required_context=None)")
                    return existing_model

                if not reload_if_context_mismatch:
                    self._loaded_models[model_key] = existing_model
                    logger.info(f"✅ Используем существующую модель (reload_if_context_mismatch=False)")
                    return existing_model

                required_with_buffer = int(required_context * 1.2)
                if current_context is not None and current_context >= required_with_buffer:
                    self._loaded_models[model_key] = existing_model
                    logger.info(
                        f"✅ Используем существующую модель (контекст достаточен: {current_context} >= {required_with_buffer})")
                    return existing_model
                else:
                    logger.warning(
                        f"🔄 Контекст существующей модели недостаточен ({current_context} < {required_with_buffer}), выгружаем")
                    self.client.llm.unload(model_key)
                    # после выгрузки она больше не существует
            else:
                logger.info(f"📌 Модель '{model_key}' не загружена в LM Studio")

        except Exception as e:
            logger.error(f"❌ Ошибка при проверке загруженных моделей: {e}")

        # 4. Загружаем новую модель
        if required_context is None:
            required_context = self._get_default_context(model_key)
        logger.info(f"🚀 Загружаем новую модель '{model_key}' с контекстом {required_context}")
        config = {"contextLength": required_context}
        try:
            model = self.client.llm.load_new_instance(model_key, config=config)
            self._loaded_models[model_key] = model
            logger.info(f"✅ Модель '{model_key}' успешно загружена")
            return model
        except Exception as e:
            logger.error(f"❌ Ошибка загрузки модели '{model_key}': {e}")
            raise

    def chat_complete(
        self,
        messages: List[Dict[str, str]],
        model: str,
        temperature: float = settings.METADATA_TEMPERATURE,
        max_tokens: int = 400,
        stop: Optional[List[str]] = None,
        context_length: Optional[int] = None,
        reload_if_context_mismatch: bool = True,
    ) -> str:
        logger.info(f"💬 chat_complete: model='{model}', context={context_length}, reload_mismatch={reload_if_context_mismatch}")
        llm_model = self._get_or_load_model(
            model,
            required_context=context_length,
            reload_if_context_mismatch=reload_if_context_mismatch
        )
        prediction_config = {
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if stop:
            prediction_config["stop"] = stop
        if context_length is not None:
            prediction_config["context_length"] = context_length

        response = llm_model.respond({"messages": messages}, config=prediction_config)
        return response.content.strip()

    def unload_model(self, model_key: str):
        logger.info(f"➡️ unload_model: model_key='{model_key}'")
        if model_key in self._loaded_models:
            try:
                self.client.llm.unload(model_key)
                del self._loaded_models[model_key]
                logger.info(f"✅ Модель '{model_key}' выгружена (unload_model)")
            except Exception as e:
                logger.error(f"❌ Ошибка выгрузки '{model_key}': {e}")
        else:
            logger.info(f"ℹ️ Модель '{model_key}' не загружена (unload_model пропущен)")

    def close(self):
        self.client.close()
        logger.info("Клиент закрыт")

    def get_loaded_model_info(self) -> List[Dict]:
        try:
            loaded = self.client.llm.list_loaded()
            result = []
            for model_info in loaded:
                info = {
                    "key": getattr(model_info, 'key', 'unknown'),
                }
                if hasattr(model_info, 'get_context_length'):
                    info["context_length"] = model_info.get_context_length()
                result.append(info)
            return result
        except Exception as e:
            logger.error(f"Ошибка получения информации о моделях: {e}")
            return []