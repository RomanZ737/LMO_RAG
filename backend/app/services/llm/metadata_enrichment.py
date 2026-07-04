"""
Metadata enrichment service.

Извлекает название документа и ключевые слова из содержимого PDF с помощью LLM.
"""

from pathlib import Path
from typing import List, Tuple, Optional

import pymupdf

from app.clients.lmstudio_sdk_client import LMStudioSDKClient
from app.core.config import settings


class MetadataEnrichmentService:
    def __init__(self, lm_client: Optional[LMStudioSDKClient] = None):
        self.lm_client = lm_client or LMStudioSDKClient()
        self.pages_per_step = settings.PAGES_PER_LLM_STEP
        self.max_prompt_chars = settings.get_max_prompt_chars()

    def enrich_pdf(self, pdf_path: Path) -> Tuple[str, str]:
        try:
            pages_text = self._extract_pages_text(pdf_path)
            if not pages_text:
                return "", ""

            title = self._extract_title(pages_text)
            raw_keywords = self._extract_keywords(pages_text)
            if not raw_keywords:
                return title, ""

            optimized_keywords = self._optimize_keywords(title, raw_keywords)
            return title, optimized_keywords
        finally:
            # Выгружаем модели, которые были загружены
            self.lm_client.unload_model(settings.METADATA_EXTRACTION_MODEL)
            self.lm_client.unload_model(settings.METADATA_OPTIMIZATION_MODEL)

    def _extract_pages_text(self, pdf_path: Path) -> List[str]:
        """Возвращает список текстов страниц (каждая страница – строка)."""
        pages_text = []
        try:
            doc = pymupdf.open(pdf_path)
            for page_num in range(doc.page_count):
                page = doc.load_page(page_num)
                text = page.get_text()
                if text.strip():
                    pages_text.append(text)
            doc.close()
        except Exception as e:
            print(f"Error reading PDF: {e}")
        return pages_text

    def _extract_title(self, pages_text: List[str]) -> str:
        """Извлекает название документа из первых страниц."""
        first_chunk = pages_text[:self.pages_per_step]
        if not first_chunk:
            return ""
        chunk_text = "\n".join(first_chunk)

        messages = [
            {"role": "system", "content": "Ты специалист по авиационной документации. Извлеки точное название документа. Не добавляй никаких пояснений, не пиши 'Название:', верни только название."},
            {"role": "user", "content": f"Вот текст первых страниц документа. Определи его полное название:\n\n{chunk_text}"}
        ]
        title = self.lm_client.chat_complete(
            messages=messages,
            model=settings.METADATA_EXTRACTION_MODEL,
            temperature=0.2,
            max_tokens=200,
            stop=["\n"]
        )
        # Убираем возможные префиксы, которые модель может добавить
        title = title.strip()
        if title.lower().startswith("название:"):
            title = title[len("название:"):].strip()
        return title

    def _extract_keywords(self, pages_text: List[str]) -> List[str]:
        """Итеративно извлекает ключевые слова из всех страниц."""
        all_keywords = []
        num_steps = (len(pages_text) + self.pages_per_step - 1) // self.pages_per_step

        for step in range(num_steps):
            start = step * self.pages_per_step
            end = min(start + self.pages_per_step, len(pages_text))
            chunk_text = "\n".join(pages_text[start:end])

            messages = [
                {"role": "system", "content": "Ты извлекаешь ключевые слова из авиационной документации. Возвращай только список через запятую, не более 30 терминов. Не добавляй пояснений, нумерации, не пиши 'Ключевые слова:'."},
                {"role": "user", "content": f"Извлеки ключевые слова из текста:\n\n{chunk_text}"}
            ]
            result = self.lm_client.chat_complete(
                messages=messages,
                model=settings.METADATA_EXTRACTION_MODEL,
                temperature=0.2,
                max_tokens=400,
                stop=["\n"]
            )
            if result:
                parts = [p.strip() for p in result.split(",") if p.strip()]
                all_keywords.extend(parts)

        # Убираем дубликаты (сохраняя порядок)
        seen = set()
        unique_keywords = []
        for kw in all_keywords:
            kw_lower = kw.lower()
            if kw_lower not in seen:
                seen.add(kw_lower)
                unique_keywords.append(kw)
        return unique_keywords

    def _optimize_keywords(self, title: str, raw_keywords: List[str]) -> str:
        """Вызывает LLM для оптимизации списка ключевых слов."""
        if not raw_keywords:
            return ""
        raw_str = ", ".join(raw_keywords[:100])
        messages = [
            {"role": "system", "content": "Ты оптимизируешь список ключевых слов. Удали повторы, обобщи, оставь только самые важные термины для поиска. Возвращай итоговый список через запятую. Не более 20 слов. Никаких пояснений."},
            {"role": "user", "content": f"Документ: {title}\nПредварительный список: {raw_str}\n\nОптимизированный список:"}
        ]
        optimized = self.lm_client.chat_complete(
            messages=messages,
            model=settings.METADATA_OPTIMIZATION_MODEL,
            temperature=0.2,
            max_tokens=300,
        )
        # Убираем возможные фразы вроде "Оптимизированный список:"
        optimized = optimized.strip()
        if optimized.lower().startswith("оптимизированный список"):
            optimized = optimized.split(":", 1)[-1].strip()
        return optimized

    def update_pdf_metadata(self, pdf_path: Path, title: str, keywords: str) -> None:
        from pypdf import PdfReader, PdfWriter
        try:
            reader = PdfReader(pdf_path)
            writer = PdfWriter()
            # Копируем все страницы
            for page in reader.pages:
                writer.add_page(page)
            # Добавляем метаданные
            writer.add_metadata({
                "/Title": title,
                "/Keywords": keywords,
            })
            # Записываем обратно в тот же файл
            with open(pdf_path, "wb") as f:
                writer.write(f)
            print(f"✅ Метаданные обновлены в {pdf_path}")
        except Exception as e:
            print(f"❌ Не удалось обновить метаданные PDF: {e}")