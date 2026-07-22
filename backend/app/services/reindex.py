"""
Reindex service.

Пересоздаёт чанки и индексы для документа без обогащения метаданных.
Добавлено удаление старых точек из Qdrant по пачкам с проверкой существования коллекции.
Добавлено определение языка документа и сохранение его в чанки и ревизию (май 2026).
Добавлено обязательное извлечение глоссария при переиндексации.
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
from app.core.lang_utils import detect_language
from app.services.glossary_extractor import GlossaryExtractor

# Импорты для работы с Qdrant
from app.clients.qdrant import qdrant_client
from qdrant_client.http.models import Filter, FieldCondition, MatchValue


async def delete_qdrant_points_by_revision(revision_id: int, batch_size: int = 100):
    """
    Удаляет все точки с указанным revision_id из Qdrant по пачкам.
    Если коллекция не существует, пропускает удаление.
    """
    collection_name = settings.QDRANT_COLLECTION_NAME

    # Проверяем существование коллекции
    try:
        collections = qdrant_client.get_collections()
        if collection_name not in [c.name for c in collections.collections]:
            print(f"ℹ️ Коллекция {collection_name} не существует, пропускаем удаление")
            return
    except Exception as e:
        print(f"⚠️ Ошибка при проверке коллекции: {e}, пропускаем удаление")
        return

    filter_ = Filter(
        must=[FieldCondition(key="revision_id", match=MatchValue(value=revision_id))]
    )

    total_deleted = 0
    while True:
        try:
            points, next_offset = qdrant_client.scroll(
                collection_name=collection_name,
                scroll_filter=filter_,
                limit=batch_size,
                with_payload=False,
                with_vectors=False,
            )
        except Exception as e:
            print(f"⚠️ Ошибка при scroll: {e}, возможно коллекция удалена")
            break
        if not points:
            break

        point_ids = [p.id for p in points]
        qdrant_client.delete(
            collection_name=collection_name,
            points_selector=point_ids
        )
        total_deleted += len(points)
        print(f"🗑️ Удалено {len(points)} точек (всего {total_deleted})")

        if len(points) < batch_size:
            break

    print(f"🗑️ Всего удалено {total_deleted} точек для revision_id={revision_id}")


async def reindex_revision(revision_id: int) -> None:
    """
    Пересоздаёт чанки и индексы для указанной ревизии без обогащения метаданных.
    Предварительно удаляет все старые точки из Qdrant по пачкам.
    Добавлено: определение языка документа, сохранение его в чанки и ревизию,
    а также обязательное извлечение глоссария.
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

            # --- Удаляем старые точки из Qdrant по пачкам (с проверкой коллекции) ---
            await delete_qdrant_points_by_revision(revision_id)

            # 2. Извлекаем текст из PDF
            temp_service = DocumentService(db)
            pages = await asyncio.to_thread(temp_service._extract_pages_text, pdf_path)
            if not pages:
                print(f"⚠️ Текст не извлечён для ревизии {revision_id}")
                await db.execute(
                    update(DocumentRevision)
                    .where(DocumentRevision.id == revision_id)
                    .values(processing_status=ProcessingStatus.FAILED.value)
                )
                await db.commit()
                return

            # --- 3. Определяем язык документа ---
            full_text_for_lang = " ".join(
                block["text"]
                for page in pages
                for block in page.get("blocks", [])
            )
            document_lang = detect_language(full_text_for_lang) if full_text_for_lang else 'en'
            print(f"   Определён язык документа: {document_lang}")

            # 4. Подготовка метаданных для чанков (с языком)
            chunk_metadata = {
                "workspace_id": doc.workspace_id,
                "document_title": doc.title,
                "document_type": doc.document_type,
                "revision_label": revision.revision_label,
                "file_name": revision.file_name,
                "document_id": revision.document_id,
                "revision_id": revision.id,
                "language": document_lang,
            }

            # 5. Генерация чанков
            chunking_service = ChunkingService()
            chunks = await asyncio.to_thread(chunking_service.chunk_pages, pages, chunk_metadata)

            if chunks:
                for chunk in chunks:
                    chunk["metadata"]["document_id"] = revision.document_id
                    chunk["metadata"]["revision_id"] = revision.id
                    chunk["metadata"]["language"] = document_lang

                # Удаляем старые чанки из PostgreSQL
                await ChunkStorageService(db).delete_chunks(revision.document_id, revision.id)

                # Сохраняем новые чанки в PostgreSQL
                chunk_storage = ChunkStorageService(db)
                await chunk_storage.save_chunks(chunks)
                print(f"✅ Сохранено {len(chunks)} чанков в PostgreSQL для ревизии {revision_id}")
            else:
                print(f"⚠️ Нет чанков для сохранения (ревизия {revision_id})")

            # 6. Индексация в Qdrant (создаём коллекцию, если её нет)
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

            # --- 7. Извлечение глоссария (ОБЯЗАТЕЛЬНО) ---
            extractor = GlossaryExtractor()
            full_text = " ".join(
                block["text"]
                for page in pages
                for block in page.get("blocks", [])
            )
            if full_text:
                glossary_result = extractor.extract_from_text(full_text)
                if glossary_result and glossary_result.get('glossary'):
                    revision.glossary = glossary_result['glossary']
                    revision.glossary_language = glossary_result.get('language', document_lang)
                    print(f"✅ Глоссарий обновлён: {len(glossary_result['glossary'])} терминов (язык: {revision.glossary_language})")
                else:
                    revision.glossary = None
                    revision.glossary_language = document_lang
                    print("ℹ️ Глоссарий не найден, поле очищено")
            else:
                revision.glossary = None
                revision.glossary_language = document_lang
                print("⚠️ Нет текста для извлечения глоссария")

            # Обновляем статус, язык и глоссарий (одним запросом)
            await db.execute(
                update(DocumentRevision)
                .where(DocumentRevision.id == revision_id)
                .values(
                    processing_status=ProcessingStatus.COMPLETED.value,
                    glossary_language=revision.glossary_language,
                    glossary=revision.glossary,
                )
            )
            await db.commit()
            print(f"✅ Статус ревизии {revision_id} обновлён на COMPLETED, язык: {revision.glossary_language}")

    except Exception as e:
        print(f"❌ Ошибка при переиндексации ревизии {revision_id}: {e}")
        import traceback
        traceback.print_exc()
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