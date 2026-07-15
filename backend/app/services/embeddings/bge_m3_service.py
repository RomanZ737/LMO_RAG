"""
BGE-M3 embedding service.

Использует модель BAAI/bge-m3 для генерации эмбеддингов.
Модель хранится локально в папке, указанной в settings.MODELS_DIR.
При первом запуске модель скачивается из Hugging Face, затем используется локально.
"""

import os
import logging
import traceback
from typing import List
from pathlib import Path
from sentence_transformers import SentenceTransformer

from app.core.config import settings

# Отключаем все сетевые запросы к Hugging Face (ДО импорта sentence_transformers)
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
os.environ['SENTENCE_TRANSFORMERS_HOME'] = str(settings.MODELS_DIR)



logger = logging.getLogger(__name__)


class BGEM3EmbeddingService:
    def __init__(self):
        try:
            # Определяем устройство
            try:
                import torch
                device = "cuda" if torch.cuda.is_available() else "cpu"
                logger.info(f"Используется устройство: {device}")
            except ImportError:
                device = "cpu"
                logger.info("PyTorch не найден, используется CPU")

            # Путь к локальной модели
            model_path = settings.MODELS_DIR / settings.EMBEDDING_MODEL_NAME
            logger.info(f"Загрузка модели из {model_path}")

            if not model_path.exists():
                raise FileNotFoundError(f"Модель не найдена по пути: {model_path}")

            # Загружаем модель с явным указанием пути и отключением сетевых проверок
            self.model = SentenceTransformer(
                str(model_path),
                device=device,
                local_files_only=True
            )
            logger.info(f"Модель успешно загружена из {model_path}")

        except Exception as e:
            logger.error(f"Ошибка при загрузке модели: {e}")
            logger.error(traceback.format_exc())
            raise

    def embed_text(self, text: str) -> List[float]:
        try:
            embedding = self.model.encode(text, normalize_embeddings=True)
            return embedding.tolist()
        except Exception as e:
            logger.error(f"Ошибка при генерации эмбеддинга для текста: {e}")
            raise

    def embed_documents(self, documents: List[str]) -> List[List[float]]:
        try:
            embeddings = self.model.encode(documents, normalize_embeddings=True)
            return embeddings.tolist()
        except Exception as e:
            logger.error(f"Ошибка при генерации эмбеддингов для документов: {e}")
            raise