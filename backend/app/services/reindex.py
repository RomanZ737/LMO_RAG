"""
Reindex service.

Пересоздаёт чанки и индексы для документа без обогащения метаданных.
"""

import asyncio
from pathlib import Path
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Document, DocumentRevision
from app.db.enums.processing_status import ProcessingStatus
from app.services.document import DocumentService  # для _extract_pages_text
from app.services.chunking.chunking_service import ChunkingService
from app.services.chunk_storage import ChunkStorageService
from app.services.indexing.qdrant_indexing import QdrantIndexingService
from app.core.config import settings


async def reindex_revision(revision_id: int) -> None:
    """
    Пересоздаёт чанки и индексы для указанной ревизии без обогащения метаданных.
    """
    print(f"🔄 Переиндексация ревизии {revision_id}...")

    try:
        from app.db.session import AsyncSessionLocal

        async with AsyncSessionLocal() as db:
            # 1. Загружаем ревизию и документ
            stmt = select(DocumentRevision).where(DocumentRevision.id == revision_id)
            result = await db.execute(stmt)
            revision = result.scalar_one_or_none()
            if not revision:
                print(f"❌ Ревизия {revision_id} не найдена")
                return

            doc_stmt = select(Document).where(Document.id == revision.document_id)
            doc_result = await db.execute(doc_stmt)
            doc = doc_result.scalar_one()

            pdf_path = settings.STORAGE_ROOT / revision.file_path
            if not pdf_path.exists():
                print(f"❌ Файл не найден: {pdf_path}")
                return

            # 2. Извлекаем текст из PDF
            temp_service = DocumentService(db)  # используем существующий сервис для извлечения
            pages = await asyncio.to_thread(temp_service._extract_pages_text, pdf_path)
            if not pages:
                print(f"⚠️ Текст не извлечён для ревизии {revision_id}")
                # Помечаем как FAILED
                await db.execute(
                    update(DocumentRevision)
                    .where(DocumentRevision.id == revision_id)
                    .values(processing_status=ProcessingStatus.FAILED.value)
                )
                await db.commit()
                return

            # 3. Подготовка метаданных для чанков (без pdf_title и pdf_keywords)
            chunk_metadata = {
                "workspace_id": doc.workspace_id,
                "document_title": doc.title,
                "document_type": doc.document_type,
                "revision_label": revision.revision_label,
                "file_name": revision.file_name,
                "document_id": revision.document_id,
                "revision_id": revision.id,
            }

            # 4. Генерация чанков
            chunking_service = ChunkingService()
            chunks = await asyncio.to_thread(chunking_service.chunk_pages, pages, chunk_metadata)

            if chunks:
                # Добавляем document_id и revision_id в каждый чанк
                for chunk in chunks:
                    chunk["metadata"]["document_id"] = revision.document_id
                    chunk["metadata"]["revision_id"] = revision.id

                # Удаляем старые чанки
                await ChunkStorageService(db).delete_chunks(revision.document_id, revision.id)

                # Сохраняем новые чанки в PostgreSQL
                chunk_storage = ChunkStorageService(db)
                await chunk_storage.save_chunks(chunks)
                print(f"✅ Сохранено {len(chunks)} чанков в PostgreSQL для ревизии {revision_id}")
            else:
                print(f"⚠️ Нет чанков для сохранения (ревизия {revision_id})")

            # 5. Индексация в Qdrant
            qdrant_indexer = QdrantIndexingService()
            await asyncio.to_thread(qdrant_indexer.ensure_collection, vector_size=1024)
            chunk_count = await asyncio.to_thread(
                qdrant_indexer.index_document,
                document_id=revision.document_id,
                revision_id=revision.id,
                pages=pages,
                metadata=chunk_metadata,
            )
            print(f"✅ Индексация в Qdrant завершена: {chunk_count} чанков")

            # Обновляем статус на COMPLETED
            await db.execute(
                update(DocumentRevision)
                .where(DocumentRevision.id == revision_id)
                .values(processing_status=ProcessingStatus.COMPLETED.value)
            )
            await db.commit()
            print(f"✅ Статус ревизии {revision_id} обновлён на COMPLETED")

    except Exception as e:
        print(f"❌ Ошибка при переиндексации ревизии {revision_id}: {e}")
        import traceback
        traceback.print_exc()
        # Пытаемся обновить статус на FAILED
        try:
            async with AsyncSessionLocal() as db:
                await db.execute(
                    update(DocumentRevision)
                    .where(DocumentRevision.id == revision_id)
                    .values(processing_status=ProcessingStatus.FAILED.value)
                )
                await db.commit()
        except Exception:
            pass