#!/usr/bin/env python
"""
Переиндексация одной ревизии без обогащения метаданных.
Запуск: python -m scripts.reindex_one <revision_id>
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from app.services.reindex import reindex_revision


async def main():
    if len(sys.argv) < 2:
        print("Укажите ID ревизии: python -m scripts.reindex_one 119")
        return
    revision_id = int(sys.argv[1])
    print(f"🔄 Запуск переиндексации ревизии {revision_id}...")
    await reindex_revision(revision_id)
    print(f"✅ Переиндексация ревизии {revision_id} завершена.")


if __name__ == "__main__":
    asyncio.run(main())