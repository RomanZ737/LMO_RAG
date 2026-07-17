#!/usr/bin/env python
"""
Скрипт для заполнения поля glossary у уже загруженных ревизий.
Запуск: python -m scripts.fill_glossary_for_existing

Оптимизация: поиск раздела с глоссарием по ключевым словам,
чтобы не обрабатывать весь PDF для больших документов.
"""

import asyncio
import sys
import time
import re
from pathlib import Path
from typing import Set

# Добавляем путь к backend
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from sqlalchemy import select
from app.db.session import AsyncSessionLocal
from app.db.models import DocumentRevision
from app.services.glossary_extractor import GlossaryExtractor
from app.core.config import settings

# Ключевые слова для поиска раздела с глоссарием (регистронезависимые)
GLOSSARY_KEYWORDS = [
    r'термин[s]?ы?\s+и\s+определени[яе]',
    r'определени[яе]\s+термин[о]?в',
    r'список\s+сокращени[йя]',
    r'перечень\s+сокращени[йя]',
    r'abbreviations?',
    r'glossary',
    r'terms\s+and\s+definitions',
    r'словарь\s+термин[о]?в',
    r'сокращени[яе]',
]


def find_glossary_pages(pdf_path: Path, max_pages_to_check: int = 50) -> Set[int]:
    """
    Находит номера страниц, которые могут содержать глоссарий.
    Проверяет первые и последние max_pages_to_check страниц.
    Возвращает set номеров страниц (1-based).
    """
    import pymupdf

    doc = pymupdf.open(pdf_path)
    total_pages = doc.page_count
    pages_with_glossary = set()

    # Определяем диапазоны для проверки
    pages_to_check = set()
    # Первые N страниц
    for i in range(1, min(max_pages_to_check, total_pages) + 1):
        pages_to_check.add(i)
    # Последние N страниц (если документ больше N*2)
    if total_pages > max_pages_to_check * 2:
        for i in range(total_pages - max_pages_to_check + 1, total_pages + 1):
            pages_to_check.add(i)
    else:
        # Если документ маленький, проверяем все страницы
        pages_to_check = set(range(1, total_pages + 1))

    # Ищем ключевые слова на страницах
    pattern = re.compile('|'.join(GLOSSARY_KEYWORDS), re.IGNORECASE)
    for page_num in pages_to_check:
        page = doc.load_page(page_num - 1)  # 0-based
        text = page.get_text()
        if pattern.search(text):
            # Добавляем эту страницу и 2 соседние (для контекста)
            for offset in range(-2, 3):
                neighbor = page_num + offset
                if 1 <= neighbor <= total_pages:
                    pages_with_glossary.add(neighbor)

    doc.close()
    return pages_with_glossary


async def fill_glossary_for_existing():
    print("🚀 Запуск заполнения глоссариев для существующих ревизий...")
    start_time = time.time()

    extractor = GlossaryExtractor()
    updated_count = 0
    skipped_count = 0
    failed_count = 0
    total_pages_processed = 0

    async with AsyncSessionLocal() as db:
        # Находим все ревизии, где glossary пустой (NULL)
        stmt = select(DocumentRevision).where(
            DocumentRevision.glossary.is_(None)
        )
        result = await db.execute(stmt)
        revisions = result.scalars().all()
        total = len(revisions)
        print(f"📋 Найдено ревизий с пустым глоссарием: {total}")

        for i, revision in enumerate(revisions, 1):
            rev_start = time.time()
            print(f"\n[{i}/{total}] Обработка ревизии {revision.id} (документ {revision.document_id})")

            try:
                pdf_path = settings.STORAGE_ROOT / revision.file_path
                if not pdf_path.exists():
                    print(f"   ⚠️ Файл не найден: {pdf_path}")
                    skipped_count += 1
                    continue

                # Ищем страницы с глоссарием
                glossary_pages = find_glossary_pages(pdf_path)
                print(f"   🔍 Найдено страниц с глоссарием: {len(glossary_pages)}")

                # Извлекаем текст только с этих страниц
                import pymupdf
                pages_text = []
                doc = pymupdf.open(pdf_path)
                for page_num in glossary_pages:
                    page = doc.load_page(page_num - 1)
                    text = page.get_text()
                    if text:
                        pages_text.append(text)
                doc.close()

                if not pages_text:
                    # Если не нашли страницы с глоссарием, обрабатываем весь документ (fallback)
                    print("   ⚠️ Страницы с глоссарием не найдены, обрабатываем весь документ...")
                    doc = pymupdf.open(pdf_path)
                    for page_num in range(doc.page_count):
                        page = doc.load_page(page_num)
                        text = page.get_text()
                        if text:
                            pages_text.append(text)
                    doc.close()

                if not pages_text:
                    print(f"   ⚠️ Текст не извлечён, пропускаем")
                    skipped_count += 1
                    continue

                full_text = "\n".join(pages_text)
                total_pages_processed += len(pages_text)

                # Извлекаем глоссарий
                glossary = extractor.extract_from_text(full_text)

                if glossary:
                    revision.glossary = glossary
                    await db.commit()
                    updated_count += 1
                    print(f"   ✅ Глоссарий извлечён: {len(glossary)} терминов")
                else:
                    # Если глоссарий не найден, оставляем NULL (не сохраняем пустой объект)
                    skipped_count += 1
                    print(f"   ℹ️ Глоссарий не найден, пропускаем")

                rev_elapsed = time.time() - rev_start
                print(f"   ⏱️  Время обработки: {rev_elapsed:.2f}с")

            except Exception as e:
                print(f"   ❌ Ошибка: {e}")
                failed_count += 1
                await db.rollback()
                continue

    elapsed = time.time() - start_time
    print("\n" + "=" * 50)
    print(f"📊 Итоги:")
    print(f"   Всего ревизий: {total}")
    print(f"   ✅ Обновлено: {updated_count}")
    print(f"   ⏭️  Пропущено (нет глоссария/файла): {skipped_count}")
    print(f"   ❌ Ошибок: {failed_count}")
    print(f"   📄 Обработано страниц: {total_pages_processed}")
    print(f"   ⏱️  Общее время: {elapsed:.2f}с ({elapsed / 60:.1f} мин)")
    print("=" * 50)


if __name__ == "__main__":
    asyncio.run(fill_glossary_for_existing())