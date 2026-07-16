#!/usr/bin/env python
"""
Скрипт для полной переиндексации всех документов без обогащения метаданных.

Удаляет все старые чанки из PostgreSQL и Qdrant,
затем запускает переиндексацию для каждой ревизии.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from sqlalchemy import text, select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.engine.url import URL
from qdrant_client import QdrantClient

from app.core.config import settings
from app.db.models import DocumentRevision
from app.db.enums.processing_status import ProcessingStatus
from app.services.reindex import reindex_revision
from app.db.session import AsyncSessionLocal


def get_database_url():
    """Собирает URL для PostgreSQL из компонентов настроек."""
    return URL.create(
        drivername="postgresql+asyncpg",
        username=settings.POSTGRES_USER,
        password=settings.POSTGRES_PASSWORD,
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        database=settings.POSTGRES_DB,
    )


async def clear_postgres_chunks():
    """Удаляет все записи из таблицы chunks."""
    print("🗑️  Очистка таблицы chunks в PostgreSQL...")
    engine = create_async_engine(get_database_url())
    async with engine.connect() as conn:
        await conn.execute(text("TRUNCATE TABLE chunks RESTART IDENTITY CASCADE;"))
        await conn.commit()
    print("✅ Таблица chunks очищена.")


def clear_qdrant_collection():
    """Удаляет коллекцию в Qdrant."""
    print("🗑️  Очистка коллекции Qdrant...")
    client = QdrantClient(
        host=settings.QDRANT_HOST,
        port=settings.QDRANT_PORT,
    )
    try:
        client.delete_collection(collection_name=settings.QDRANT_COLLECTION_NAME)
        print(f"✅ Коллекция '{settings.QDRANT_COLLECTION_NAME}' удалена.")
    except Exception as e:
        print(f"⚠️  Коллекция не существовала или ошибка: {e}")


async def get_revisions_to_process():
    """Возвращает список ID ревизий для переобработки (все, кроме PROCESSING)."""
    async with AsyncSessionLocal() as db:
        stmt = select(DocumentRevision.id).where(
            DocumentRevision.processing_status.in_(
                [ProcessingStatus.COMPLETED.value, ProcessingStatus.FAILED.value]
            )
        )
        result = await db.execute(stmt)
        ids = [row[0] for row in result.all()]
        print(f"📋 Найдено ревизий для переобработки: {len(ids)}")
        return ids


async def main():
    print("🚀 Запуск полной переиндексации (без обогащения метаданных)...")

    # 1. Очищаем БД и Qdrant
    await clear_postgres_chunks()
    clear_qdrant_collection()

    # 2. Получаем список ревизий
    revision_ids = await get_revisions_to_process()
    if not revision_ids:
        print("⚠️  Нет ревизий для обработки.")
        return

    # 3. Обрабатываем параллельно
    semaphore = asyncio.Semaphore(5)  # до 5 одновременно
    async def process_with_semaphore(rev_id):
        async with semaphore:
            await reindex_revision(rev_id)

    tasks = [process_with_semaphore(rev_id) for rev_id in revision_ids]
    print(f"⏳ Запуск обработки {len(tasks)} ревизий...")
    await asyncio.gather(*tasks)

    print("🎉 Все ревизии обработаны!")


if __name__ == "__main__":
    asyncio.run(main())