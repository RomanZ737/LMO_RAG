import uuid
import json
import logging
from typing import List, Dict, Any
import time


from app.core.config import settings
from app.services.embeddings.bge_m3_service import BGEM3EmbeddingService
from app.services.chunking.chunking_service import ChunkingService
from qdrant_client import QdrantClient
from qdrant_client.http.models import Filter, FieldCondition, MatchValue, PointStruct, VectorParams, Distance

logger = logging.getLogger(__name__)

# Вспомогательная функция для вывода в консоль
def log_info(msg: str):
    logger.info(msg)
    print(msg, flush=True)


class QdrantIndexingService:
    BATCH_SIZE = 50  # уменьшили с 100 до 50 для большей безопасности

    def __init__(self):
        self.client = QdrantClient(
            host=settings.QDRANT_HOST,
            port=settings.QDRANT_PORT,
        )
        self.embedding_service = BGEM3EmbeddingService()
        self.chunking_service = ChunkingService()
        self.collection_name = settings.QDRANT_COLLECTION_NAME

    def ensure_collection(self, vector_size: int = 1024) -> None:
        collections = self.client.get_collections().collections
        if not any(c.name == self.collection_name for c in collections):
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(
                    size=vector_size,
                    distance=Distance.COSINE,
                ),
            )
            log_info(f"✅ Коллекция '{self.collection_name}' создана в Qdrant")

    def index_document(
        self,
        document_id: int,
        revision_id: int,
        pages: List[Dict[str, Any]],
        metadata: Dict[str, Any],
    ) -> int:
        chunks = self.chunking_service.chunk_pages(pages, metadata)
        if not chunks:
            log_info("⚠️ Нет чанков для индексации")
            return 0

        total = len(chunks)
        log_info(f"📊 Сгенерировано {total} чанков для документа {document_id}, ревизия {revision_id}")

        texts = [c["text"] for c in chunks]
        log_info("⏳ Генерация эмбеддингов...")
        embeddings = self.embedding_service.embed_documents(texts)
        log_info(f"✅ Эмбеддинги сгенерированы, размерность: {len(embeddings[0])}")

        total_packets = (total + self.BATCH_SIZE - 1) // self.BATCH_SIZE
        for packet_idx in range(total_packets):
            start = packet_idx * self.BATCH_SIZE
            end = min(start + self.BATCH_SIZE, total)
            batch = chunks[start:end]
            batch_vectors = embeddings[start:end]

            points = []
            for j, (chunk, vector) in enumerate(zip(batch, batch_vectors)):
                point_id = str(uuid.uuid4())
                payload = {
                    "document_id": document_id,
                    "revision_id": revision_id,
                    "text": chunk["text"],
                    **chunk["metadata"],
                }
                points.append(PointStruct(id=point_id, vector=vector, payload=payload))

            # Лог размера пакета
            payload_size = len(json.dumps([p.dict() for p in points]))
            log_info(f"📦 Пакет {packet_idx + 1}/{total_packets}: {len(points)} точек, размер JSON: {payload_size / 1024 / 1024:.2f} MB")

            self.client.upsert(
                collection_name=self.collection_name,
                points=points,
            )
            log_info(f"✅ Пакет {packet_idx + 1}/{total_packets} отправлен")

        log_info(f"✅ Индексировано {total} чанков для документа {document_id}, ревизия {revision_id}")
        return total

    def delete_document(self, document_id: int, revision_id: int) -> None:
        """Удаляет все чанки документа по document_id и revision_id."""
        start = time.time()
        try:
            self.client.delete(
                collection_name=self.collection_name,
                points_selector=Filter(
                    must=[
                        FieldCondition(key="document_id", match=MatchValue(value=document_id)),
                        FieldCondition(key="revision_id", match=MatchValue(value=revision_id)),
                    ]
                )
            )
            elapsed = time.time() - start
            print(f"🗑️ Удалены чанки для документа {document_id}, ревизия {revision_id} (за {elapsed:.2f}с)")
        except Exception as e:
            print(f"❌ Ошибка при удалении из Qdrant: {e}")
            raise