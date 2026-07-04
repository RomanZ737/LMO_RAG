"""
BGE-M3 embedding service.

Использует модель BAAI/bge-m3 для генерации эмбеддингов.
Модель хранится локально в папке, указанной в settings.MODELS_DIR.
При первом запуске модель скачивается из Hugging Face, затем используется локально.
"""

import os
import logging
from typing import List

from sentence_transformers import SentenceTransformer

from app.core.config import settings

logger = logging.getLogger(__name__)

# Указываем папку для хранения моделей (чтобы не использовать системный кэш)
os.environ['SENTENCE_TRANSFORMERS_HOME'] = str(settings.MODELS_DIR)


class BGEM3EmbeddingService:
    def __init__(self):
        # Определяем устройство: CUDA если доступно, иначе CPU
        try:
            import torch
            device = "cuda" if torch.cuda.is_available() else "cpu"
            logger.info(f"Используется устройство: {device}")
        except ImportError:
            device = "cpu"
            logger.info("PyTorch не найден, используется CPU")

        # Загружаем модель (если её нет в MODELS_DIR, она скачается автоматически)
        self.model = SentenceTransformer(
            settings.EMBEDDING_MODEL_NAME,
            device=device
        )
        logger.info(f"Модель загружена из {settings.MODELS_DIR / settings.EMBEDDING_MODEL_NAME}")

    def embed_text(self, text: str) -> List[float]:
        """Генерирует эмбеддинг для одного текста."""
        # normalize_embeddings=True — важно для bge-m3
        embedding = self.model.encode(text, normalize_embeddings=True)
        return embedding.tolist()

    def embed_documents(self, documents: List[str]) -> List[List[float]]:
        """Генерирует эмбеддинги для нескольких текстов (батчем)."""
        embeddings = self.model.encode(documents, normalize_embeddings=True)
        return embeddings.tolist()