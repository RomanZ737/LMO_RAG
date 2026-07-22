#!/usr/bin/env python
"""
Удаление всех точек из Qdrant для указанной ревизии.
Запуск: python -m scripts.delete_qdrant_revision 119
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from app.clients.qdrant import qdrant_client
from app.core.config import settings
from qdrant_client.http.models import Filter, FieldCondition, MatchValue


async def main():
    if len(sys.argv) < 2:
        print("Укажите ID ревизии: python -m scripts.delete_qdrant_revision 119")
        return
    revision_id = int(sys.argv[1])

    collection = settings.QDRANT_COLLECTION_NAME

    filter_ = Filter(
        must=[FieldCondition(key="revision_id", match=MatchValue(value=revision_id))]
    )

    # Удаляем сразу, без предварительного scroll
    qdrant_client.delete(
        collection_name=collection,
        points_selector=filter_
    )
    print(f"✅ Удалены точки для revision_id={revision_id}")


if __name__ == "__main__":
    asyncio.run(main())