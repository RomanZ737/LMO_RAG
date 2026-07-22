#!/usr/bin/env python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from app.db.session import AsyncSessionLocal
from sqlalchemy import select, func
from app.db.models import DocumentRevision, Chunk
import asyncio


async def main():
    async with AsyncSessionLocal() as db:
        stmt = select(
            DocumentRevision.id,
            DocumentRevision.document_id,
            DocumentRevision.revision_label,
            DocumentRevision.processing_status,
            func.count(Chunk.id).label('chunk_count')
        ).outerjoin(Chunk, Chunk.revision_id == DocumentRevision.id) \
            .group_by(DocumentRevision.id) \
            .order_by(DocumentRevision.processing_status)

        result = await db.execute(stmt)
        rows = result.all()

        print("ID  DocID  Status    Chunks  Label")
        print("-" * 60)
        for row in rows:
            print(f"{row.id:3} {row.document_id:5} {row.processing_status:8} {row.chunk_count:6}  {row.revision_label}")

        # Ревизии без чанков
        empty = [r for r in rows if r.chunk_count == 0 and r.processing_status == 'COMPLETED']
        if empty:
            print("\n⚠️ Ревизии без чанков (COMPLETED):")
            for r in empty:
                print(f"  Rev {r.id} (doc {r.document_id})")


if __name__ == "__main__":
    asyncio.run(main())