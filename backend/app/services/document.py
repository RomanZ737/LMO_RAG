"""
Document service.

Упрощённая версия: только сохранение документа и ревизии, без LLM и Qdrant.
Тяжёлые операции (обогащение метаданных, индексация, сохранение чанков) вынесены в фоновую задачу.
"""

import sys
import asyncio
from pathlib import Path
from typing import List, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from app.db.models import Document, DocumentRevision
from app.db.enums.processing_status import ProcessingStatus
from app.services.storage.local_storage import LocalStorageService
from app.core.config import settings
from app.services.glossary_extractor import GlossaryExtractor
from app.core.lang_utils import detect_language  # <-- добавлен импорт


# Принудительный вывод
def pprint(*args):
    print(*args, flush=True)


class DocumentService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.storage = LocalStorageService()

    def _extract_pages_text(self, pdf_path: Path) -> List[Dict[str, Any]]:
        import pymupdf
        pages = []
        try:
            doc = pymupdf.open(pdf_path)
            for page_num in range(doc.page_count):
                page = doc.load_page(page_num)
                page_dict = page.get_text("dict")
                blocks = page_dict.get("blocks", [])
                block_list = []
                for block in blocks:
                    if "lines" in block:
                        for line in block["lines"]:
                            for span in line["spans"]:
                                text = span["text"].strip()
                                if text:
                                    block_list.append({
                                        "text": text,
                                        "bbox": span["bbox"],
                                        "size": span["size"],
                                        "flags": span["flags"],
                                    })
                pages.append({
                    "page_num": page_num + 1,
                    "blocks": block_list,
                })
            doc.close()
        except Exception as e:
            pprint(f"⚠️ Ошибка извлечения текста: {e}")
        return pages

    async def create_document_revision(
        self,
        workspace_id: int,
        document_title: str,
        document_type: str,
        revision_label: str,
        file_content: bytes,
        original_filename: str,
        created_by: int,
        revision_number: int | None = None,
        effective_date: str | None = None,
        document_code: str | None = None,
        aircraft_type: str | None = None,
    ) -> int:
        pprint("🔵 create_document_revision: начало")

        # Проверяем существование документа с таким названием
        stmt = select(Document).where(
            Document.workspace_id == workspace_id,
            Document.title == document_title
        )
        result = await self.db.execute(stmt)
        doc = result.scalar_one_or_none()

        if doc:
            pprint(f"   Документ с названием '{document_title}' уже существует (id={doc.id})")
            if document_code is not None:
                doc.document_code = document_code
                pprint(f"   Обновлён document_code: {document_code}")
            if aircraft_type is not None:
                doc.aircraft_type = aircraft_type
                pprint(f"   Обновлён aircraft_type: {aircraft_type}")
            document_id = doc.id
        else:
            doc = Document(
                workspace_id=workspace_id,
                title=document_title,
                document_type=document_type,
                document_code=document_code or '',
                aircraft_type=aircraft_type or '',
                created_by=created_by,
            )
            self.db.add(doc)
            await self.db.flush()
            document_id = doc.id
            pprint(f"   Создан новый документ id={document_id}")

        eff_date = None
        if effective_date:
            from datetime import datetime
            eff_date = datetime.strptime(effective_date, "%Y-%m-%d").date()

        revision = DocumentRevision(
            document_id=document_id,
            revision_label=revision_label,
            revision_number=revision_number,
            effective_date=eff_date,
            file_name=original_filename,
            file_path="",
            checksum="",
            page_count=0,
            file_size=0,
            created_by=created_by,
            processing_status=ProcessingStatus.PROCESSING.value,
        )
        self.db.add(revision)
        await self.db.flush()
        pprint(f"   Ревизия создана, id={revision.id}")

        pprint("   Сохранение PDF...")
        file_meta = await asyncio.to_thread(
            self.storage.save_pdf,
            file_content=file_content,
            original_filename=original_filename,
            workspace_id=workspace_id,
            document_id=document_id,
            revision_id=revision.id,
        )
        pprint(f"   PDF сохранён, file_path={file_meta['file_path']}")

        revision.file_name = file_meta["file_name"]
        revision.file_path = file_meta["file_path"]
        revision.checksum = file_meta["checksum"]
        revision.page_count = file_meta["page_count"]
        revision.file_size = file_meta["file_size"]

        await self.db.commit()
        pprint("   Коммит выполнен")
        return revision.id


# ===== Фоновая задача =====

from app.db.session import AsyncSessionLocal
from app.services.llm.metadata_enrichment import MetadataEnrichmentService
from app.services.indexing.qdrant_indexing import QdrantIndexingService
from app.services.chunk_storage import ChunkStorageService
from app.services.chunking.chunking_service import ChunkingService


async def process_document_after_upload(revision_id: int):
    """
    Фоновый процесс:
    1. Обогащение метаданных через LLM (Title, Keywords)
    2. Запись метаданных в БД и в PDF
    3. Извлечение текста, чанкинг
    4. Определение языка документа и сохранение в метаданные чанков
    5. Сохранение чанков в PostgreSQL (для полнотекстового поиска)
    6. Индексация в Qdrant (чанкинг → эмбеддинги → upsert)
    7. Извлечение глоссария из текста и сохранение в ревизию (с указанием языка)
    """
    pprint(f"🚀🚀🚀 Фоновая задача ЗАПУЩЕНА для revision_id={revision_id}")

    try:
        async with AsyncSessionLocal() as db:
            stmt = select(DocumentRevision).where(DocumentRevision.id == revision_id)
            result = await db.execute(stmt)
            revision = result.scalar_one_or_none()
            if not revision:
                pprint(f"❌ Ревизия {revision_id} не найдена")
                return
            pprint(f"   Ревизия загружена, document_id={revision.document_id}")

            pdf_path = settings.STORAGE_ROOT / revision.file_path
            if not pdf_path.exists():
                pprint(f"❌ Файл не найден: {pdf_path}")
                return
            pprint(f"   Файл найден: {pdf_path}")

            # --- 1. Обогащение метаданных ---
            pprint("⏳ Обогащение метаданных через LLM...")
            metadata_enricher = MetadataEnrichmentService()
            title, keywords = await asyncio.to_thread(metadata_enricher.enrich_pdf, pdf_path)
            pprint(f"   Получены title: {title[:50] if title else 'empty'}..., keywords: {keywords[:50] if keywords else 'empty'}...")

            if title or keywords:
                if title:
                    revision.pdf_title = title
                if keywords:
                    revision.pdf_keywords = keywords
                await db.commit()
                await asyncio.to_thread(metadata_enricher.update_pdf_metadata, pdf_path, title, keywords)
                pprint(f"✅ Метаданные обновлены для ревизии {revision_id}")
            else:
                pprint("   ⚠️ Метаданные пустые")

            # --- 2. Извлечение текста ---
            temp_service = DocumentService(db)
            pages = await asyncio.to_thread(temp_service._extract_pages_text, pdf_path)
            if not pages:
                pprint(f"⚠️ Текст не извлечён, индексация пропущена (rev={revision_id})")
                await db.execute(
                    update(DocumentRevision)
                    .where(DocumentRevision.id == revision_id)
                    .values(processing_status=ProcessingStatus.FAILED.value)
                )
                await db.commit()
                return
            pprint(f"   Извлечено страниц: {len(pages)}")

            # --- 3. Получение данных документа ---
            doc_stmt = select(Document).where(Document.id == revision.document_id)
            doc_result = await db.execute(doc_stmt)
            doc = doc_result.scalar_one()
            workspace_id = doc.workspace_id
            document_title = doc.title
            document_type = doc.document_type

            # --- 4. Определение языка документа ---
            full_text_for_lang = " ".join(
                block["text"]
                for page in pages
                for block in page.get("blocks", [])
            )
            document_lang = detect_language(full_text_for_lang) if full_text_for_lang else 'en'
            pprint(f"   Определён язык документа: {document_lang}")

            # --- 5. Подготовка метаданных для чанков (с языком) ---
            chunk_metadata = {
                "workspace_id": workspace_id,
                "document_title": document_title,
                "document_type": document_type,
                "revision_label": revision.revision_label,
                "file_name": revision.file_name,
                "document_id": revision.document_id,
                "revision_id": revision.id,
                "language": document_lang,   # <-- добавлено
            }

            # --- 6. Генерация чанков и сохранение в PostgreSQL ---
            pprint("⏳ Генерация чанков для PostgreSQL...")
            chunking_service = ChunkingService()
            chunks = await asyncio.to_thread(chunking_service.chunk_pages, pages, chunk_metadata)

            if chunks:
                for chunk in chunks:
                    chunk["metadata"]["document_id"] = revision.document_id
                    chunk["metadata"]["revision_id"] = revision.id
                    # Убедимся, что язык есть в каждом чанке
                    chunk["metadata"]["language"] = document_lang

                # Удаляем старые чанки (асинхронно)
                await ChunkStorageService(db).delete_chunks(revision.document_id, revision.id)

                # Сохраняем новые чанки
                chunk_storage = ChunkStorageService(db)
                await chunk_storage.save_chunks(chunks)
                pprint(f"✅ Сохранено {len(chunks)} чанков в PostgreSQL для ревизии {revision_id}")
            else:
                pprint(f"⚠️ Нет чанков для сохранения в PostgreSQL (ревизия {revision_id})")

            # --- 7. Индексация в Qdrant ---
            pprint("⏳ Индексация в Qdrant...")
            qdrant_indexer = QdrantIndexingService()
            await asyncio.to_thread(qdrant_indexer.ensure_collection, vector_size=1024)
            chunk_count = await asyncio.to_thread(
                qdrant_indexer.index_document,
                document_id=revision.document_id,
                revision_id=revision.id,
                pages=pages,
                metadata=chunk_metadata,
            )
            pprint(f"✅ Индексация завершена: {chunk_count} чанков")

            # --- 8. Извлечение глоссария из текста (с сохранением языка) ---
            pprint("⏳ Извлечение глоссария...")
            full_text = " ".join(
                block["text"]
                for page in pages
                for block in page.get("blocks", [])
            )

            if full_text:
                extractor = GlossaryExtractor()
                glossary = extractor.extract_from_text(full_text)
                if glossary:
                    revision.glossary = glossary
                    revision.glossary_language = document_lang   # <-- сохраняем язык глоссария
                    await db.commit()
                    pprint(f"✅ Глоссарий извлечён: {len(glossary)} терминов (язык: {document_lang})")
                else:
                    pprint("   ℹ️ Глоссарий не найден в тексте")
            else:
                pprint("   ⚠️ Нет текста для извлечения глоссария")

            # --- 9. Обновление статуса на COMPLETED ---
            await db.execute(
                update(DocumentRevision)
                .where(DocumentRevision.id == revision_id)
                .values(processing_status=ProcessingStatus.COMPLETED.value)
            )
            await db.commit()
            pprint(f"✅ Статус ревизии {revision_id} обновлён на COMPLETED")

    except Exception as e:
        pprint(f"❌❌❌ ОШИБКА в фоновой задаче: {type(e).__name__}: {e}")
        try:
            async with AsyncSessionLocal() as db:
                await db.execute(
                    update(DocumentRevision)
                    .where(DocumentRevision.id == revision_id)
                    .values(processing_status=ProcessingStatus.FAILED.value)
                )
                await db.commit()
        except Exception as inner_e:
            pprint(f"❌ Не удалось обновить статус: {inner_e}")
        import traceback
        traceback.print_exc()