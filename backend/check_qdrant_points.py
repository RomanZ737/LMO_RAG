# check_qdrant_rev119.py
import asyncio
from app.clients.qdrant import qdrant_client
from app.core.config import settings
from qdrant_client.http.models import Filter, FieldCondition, MatchValue


async def main():
    collection = settings.QDRANT_COLLECTION_NAME

    # 1. Считаем общее количество точек
    info = qdrant_client.get_collection(collection)
    print(f"Всего точек в коллекции: {info.points_count}")

    # 2. Фильтруем по revision_id = 119
    filter_ = Filter(
        must=[FieldCondition(key="revision_id", match=MatchValue(value=119))]
    )
    points, next_offset = qdrant_client.scroll(
        collection_name=collection,
        scroll_filter=filter_,
        limit=100,  # если больше 100, увеличим
        with_payload=True,
        with_vectors=False,
    )

    print(f"Найдено точек для revision_id=119: {len(points)}")

    # 3. Покажем первые 5 текстов (если есть)
    for i, point in enumerate(points[:5]):
        payload = point.payload
        text = payload.get("text", "")[:100]
        print(f"{i + 1}. ID={point.id}, текст: {text}...")


if __name__ == "__main__":
    asyncio.run(main())