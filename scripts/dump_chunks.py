#!/usr/bin/env python
"""
Экспорт чанков для ревизии.
Запуск: python -m scripts.export_chunks <revision_id>
"""
import asyncio
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from app.db.session import AsyncSessionLocal
from app.db.models import Chunk
from sqlalchemy import select

async def main():
    if len(sys.argv) < 2:
        print("Укажите ID ревизии: python -m scripts.export_chunks 119")
        return
    revision_id = int(sys.argv[1])

    async with AsyncSessionLocal() as db:
        stmt = select(Chunk).where(Chunk.revision_id == revision_id).order_by(Chunk.chunk_index)
        result = await db.execute(stmt)
        chunks = result.scalars().all()

        data = []
        for ch in chunks:
            data.append({
                "id": ch.id,
                "chunk_index": ch.chunk_index,
                "text": ch.text,
                "page_start": ch.page_start,
                "page_end": ch.page_end,
                "document_id": ch.document_id,
                "revision_id": ch.revision_id,
                "payload": ch.payload,
            })

        filename = f"chunks_rev{revision_id}.json"
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        print(f"✅ Выгружено {len(data)} чанков в {filename}")

if __name__ == "__main__":
    asyncio.run(main())