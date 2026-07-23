"""
Скрипт для просмотра всех чанков в Qdrant для заданной revision_id.
Показывает, какие чанки есть в Qdrant и их метаданные.
"""
from alembic.util import rev_id
from qdrant_client import QdrantClient
from app.core.config import settings


doc_rev_id = 108
chunk_id = 4934

def get_qdrant_points_by_revision(revision_id: int, limit: int = 100):
    """
    Получает все точки из Qdrant для указанной revision_id.
    """
    client = QdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT)

    # Используем scroll для получения всех точек с фильтром по revision_id
    # Если у вас много точек, используйте scroll с пагинацией
    scroll_result = client.scroll(
        collection_name=settings.QDRANT_COLLECTION_NAME,
        scroll_filter={
            "must": [
                {
                    "key": "revision_id",
                    "match": {"value": revision_id}
                }
            ]
        },
        limit=limit,
        with_payload=True,
        with_vectors=False,  # Не загружаем векторы для скорости
    )

    points = scroll_result[0]  # список точек

    print(f"\n📊 Найдено {len(points)} точек в Qdrant для revision_id={revision_id}")

    # Показываем первые 10 точек
    print("\n📝 Точки в Qdrant (первые 10):")
    for point in points[:10]:
        payload = point.payload or {}
        print(f"   point.id={point.id}, chunk_index={payload.get('chunk_index')}, document_id={payload.get('document_id')}")

    return points


def compare_with_postgres(revision_id: int, qdrant_points: list):
    """
    Сравнивает чанки в Qdrant с чанками в PostgreSQL.
    """
    from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy import select
    from app.db.models import Chunk
    from app.core.config import settings

    import asyncio

    DATABASE_URL = f"postgresql+asyncpg://{settings.POSTGRES_USER}:{settings.POSTGRES_PASSWORD}@{settings.POSTGRES_HOST}:{settings.POSTGRES_PORT}/{settings.POSTGRES_DB}"
    engine = create_async_engine(DATABASE_URL, echo=False)
    AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def get_pg_chunks():
        async with AsyncSessionLocal() as session:
            stmt = select(Chunk).where(Chunk.revision_id == revision_id)
            result = await session.execute(stmt)
            return result.scalars().all()

    pg_chunks = asyncio.run(get_pg_chunks())

    # Создаём множества ID для сравнения
    qdrant_ids = {point.id for point in qdrant_points}
    pg_ids = {chunk.id for chunk in pg_chunks}

    print(f"\n📊 Сравнение:")
    print(f"   PostgreSQL: {len(pg_ids)} чанков")
    print(f"   Qdrant: {len(qdrant_ids)} точек")

    # Находим расхождения
    only_in_pg = pg_ids - qdrant_ids
    only_in_qdrant = qdrant_ids - pg_ids

    if only_in_pg:
        print(f"\n❌ Чанки только в PostgreSQL (отсутствуют в Qdrant): {len(only_in_pg)}")
        print(f"   Первые 10: {list(only_in_pg)[:10]}")

    if only_in_qdrant:
        print(f"\n⚠️ Точки только в Qdrant (отсутствуют в PostgreSQL): {len(only_in_qdrant)}")
        print(f"   Первые 10: {list(only_in_qdrant)[:10]}")

    if not only_in_pg and not only_in_qdrant:
        print("\n✅ Все чанки совпадают! PostgreSQL и Qdrant синхронизированы.")

    return only_in_pg, only_in_qdrant


def main():
    revision_id = doc_rev_id  # <--  ревизия

    print(f"🔍 Проверка чанков в Qdrant для revision_id={revision_id}")

    # Получаем точки из Qdrant
    qdrant_points = get_qdrant_points_by_revision(revision_id, limit=500)

    # Сравниваем с PostgreSQL
    compare_with_postgres(revision_id, qdrant_points)

    # Проверяем конкретный чанк
    target_chunk_id = chunk_id
    found = any(point.id == target_chunk_id for point in qdrant_points)
    if found:
        print(f"\n✅ Чанк с id={target_chunk_id} НАЙДЕН в Qdrant!")
    else:
        print(f"\n❌ Чанк с id={target_chunk_id} НЕ НАЙДЕН в Qdrant")


if __name__ == "__main__":
    main()