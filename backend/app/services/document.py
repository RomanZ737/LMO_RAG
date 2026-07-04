"""
Document service.

Упрощённая версия: только сохранение документа и ревизии, без LLM и Qdrant.
Тяжёлые операции (обогащение метаданных, индексация, сохранение чанков) вынесены в фоновую задачу.
"""

import sys
from pathlib import Path
from typing import List, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.models import Document, DocumentRevision
from app.services.storage.local_storage import LocalStorageService
from app.core.config import settings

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
    ) -> int:
        pprint("🔵 create_document_revision: начало")
        doc = Document(
            workspace_id=workspace_id,
            title=document_title,
            document_type=document_type,
            created_by=created_by,
        )
        self.db.add(doc)
        await self.db.flush()
        pprint(f"   Документ создан, id={doc.id}")

        revision = DocumentRevision(
            document_id=doc.id,
            revision_label=revision_label,
            file_name=original_filename,
            file_path="",
            checksum="",
            page_count=0,
            file_size=0,
            created_by=created_by,
        )
        self.db.add(revision)
        await self.db.flush()
        pprint(f"   Ревизия создана, id={revision.id}")

        pprint("   Сохранение PDF...")
        file_meta = self.storage.save_pdf(
            file_content=file_content,
            original_filename=original_filename,
            workspace_id=workspace_id,
            document_id=doc.id,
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
    4. Сохранение чанков в PostgreSQL (для полнотекстового поиска)
    5. Индексация в Qdrant (чанкинг → эмбеддинги → upsert)
    """
    pprint(f"🚀🚀🚀 Фоновая задача ЗАПУЩЕНА для revision_id={revision_id}")
    try:
        async with AsyncSessionLocal() as db:
            # --- Загрузка ревизии ---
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
            title, keywords = metadata_enricher.enrich_pdf(pdf_path)
            pprint(f"   Получены title: {title[:50] if title else 'empty'}..., keywords: {keywords[:50] if keywords else 'empty'}...")

            if title or keywords:
                if title:
                    revision.pdf_title = title
                if keywords:
                    revision.pdf_keywords = keywords
                await db.commit()
                metadata_enricher.update_pdf_metadata(pdf_path, title, keywords)
                pprint(f"✅ Метаданные обновлены для ревизии {revision_id}")
            else:
                pprint("   ⚠️ Метаданные пустые")

            # --- 2. Извлечение текста ---
            temp_service = DocumentService(db)
            pages = temp_service._extract_pages_text(pdf_path)
            if not pages:
                pprint(f"⚠️ Текст не извлечён, индексация пропущена (rev={revision_id})")
                return
            pprint(f"   Извлечено страниц: {len(pages)}")

            # --- 3. Получение данных документа ---
            doc_stmt = select(Document).where(Document.id == revision.document_id)
            doc_result = await db.execute(doc_stmt)
            doc = doc_result.scalar_one()
            workspace_id = doc.workspace_id
            document_title = doc.title
            document_type = doc.document_type

            # --- 4. Подготовка метаданных для чанков ---
            chunk_metadata = {
                "workspace_id": workspace_id,
                "document_title": document_title,
                "document_type": document_type,
                "revision_label": revision.revision_label,
                "file_name": revision.file_name,
                "document_id": revision.document_id,
                "revision_id": revision.id,
            }

            # --- 5. Генерация чанков и сохранение в PostgreSQL ---
            pprint("⏳ Генерация чанков для PostgreSQL...")
            chunking_service = ChunkingService()
            chunks = chunking_service.chunk_pages(pages, chunk_metadata)

            if chunks:
                # Добавляем document_id и revision_id в каждый чанк (уже есть, но на всякий случай)
                for chunk in chunks:
                    chunk["metadata"]["document_id"] = revision.document_id
                    chunk["metadata"]["revision_id"] = revision.id

                # Удаляем старые чанки этой ревизии (если были)
                await ChunkStorageService(db).delete_chunks(revision.document_id, revision.id)

                # Сохраняем новые чанки
                chunk_storage = ChunkStorageService(db)
                await chunk_storage.save_chunks(chunks)
                pprint(f"✅ Сохранено {len(chunks)} чанков в PostgreSQL для ревизии {revision_id}")
            else:
                pprint(f"⚠️ Нет чанков для сохранения в PostgreSQL (ревизия {revision_id})")

            # --- 6. Индексация в Qdrant ---
            pprint("⏳ Индексация в Qdrant...")
            qdrant_indexer = QdrantIndexingService()
            qdrant_indexer.ensure_collection(vector_size=1024)
            chunk_count = qdrant_indexer.index_document(
                document_id=revision.document_id,
                revision_id=revision.id,
                pages=pages,
                metadata=chunk_metadata,
            )
            pprint(f"✅ Индексация завершена: {chunk_count} чанков")

    except Exception as e:
        pprint(f"❌❌❌ ОШИБКА в фоновой задаче: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()