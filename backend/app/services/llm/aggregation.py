"""
Aggregation service.

Выполняет агрегацию результатов поиска через LLM (LM Studio)
и преобразует ответ в HTML для отображения в интерфейсе.
"""

import markdown
from typing import List, Dict, Any, Optional
from app.clients.lmstudio_sdk_client import LMStudioSDKClient
from app.core.config import settings


class AggregationService:
    def __init__(self):
        self.lm_client = LMStudioSDKClient()

    def _build_prompt(
        self,
        query: str,
        results: List[Dict[str, Any]],
        workspace_descriptions: List[str],
        search_type: str,
    ) -> str:
        workspaces_text = ""
        for i, desc in enumerate(workspace_descriptions, start=1):
            workspaces_text += f"{i}. {desc if desc else 'Неизвестное хранилище'}\n"

        results_text = ""
        for idx, item in enumerate(results, start=1):
            meta = item.get("metadata", {})
            text = item.get("text", "")
            score = item.get("score", 0)
            page_start = meta.get("page_start")
            page_end = meta.get("page_end")
            section = meta.get("section_title", "")
            doc_title = meta.get("document_title", "")
            revision_id = meta.get("revision_id")
            pdf_link = f"/pdf/{revision_id}#page={page_start}" if revision_id and page_start else "#"

            results_text += f"{idx}. Текст: {text}\n"
            results_text += f"   Оценка: {score:.4f}\n"
            results_text += f"   Документ: {doc_title}\n"
            results_text += f"   Страницы: {page_start}-{page_end}\n"
            results_text += f"   Раздел: {section}\n"
            results_text += f"   Ссылка: {pdf_link}\n\n"

        prompt = f"""
Выполнен поиск по следующим пространствам документов:
{workspaces_text}

Тип поиска: {search_type}

Поисковый запрос: "{query}"

Ниже представлены неформатированные результаты поиска. Ваша задача:
1. **Отформатировать ответ** в виде связного, структурированного текста, используя Markdown-разметку (заголовки, жирный шрифт, списки, переносы строк).
2. **Выделить наиболее релевантные ответы** на запрос. Если есть несколько, перечислите их по порядку.
3. **Избегайте дублирования** – если несколько источников содержат одинаковую информацию, объедините их в один пункт с указанием всех источников.
4. **Указывайте источники** для каждого факта: название документа, номер страницы, раздел и гиперссылку на PDF.
5. **Переводите авиационные термины** на русский язык (например, "cross wind – боковой ветер").
6. Если есть ссылка на таблицу, включите её содержимое в ответ.

Результаты:
{results_text}

Оформите ответ в виде:
- Краткого вступления (1–2 предложения).
- Основного содержания с пунктами или списками.
- Ссылок на источники в конце или после каждого пункта.

Ответ должен быть **читаемым и хорошо структурированным**.
"""
        return prompt

    def _calculate_context_length(self, prompt: str) -> int:
        tokens_estimate = len(prompt) // 4
        required = int(tokens_estimate * settings.AGGREGATION_CONTEXT_FACTOR)
        required += settings.AGGREGATION_MAX_TOKENS
        return min(required, settings.AGGREGATION_MAX_CONTEXT_TOKENS)

    def aggregate(
        self,
        query: str,
        results: List[Dict[str, Any]],
        workspace_descriptions: Optional[List[str]] = None,
        search_type: str = "hybrid",
    ) -> tuple[str, str]:
        """
        Выполняет агрегацию и возвращает (raw_markdown, html).
        """
        if not results:
            return "Нет результатов для агрегации.", "Нет результатов для агрегации."

        workspace_descriptions = workspace_descriptions or []

        prompt = self._build_prompt(query, results, workspace_descriptions, search_type)
        context_length = self._calculate_context_length(prompt)

        try:
            response = self.lm_client.chat_complete(
                messages=[
                    {"role": "system", "content": "Ты – помощник, который обрабатывает результаты поиска и даёт структурированный ответ в формате Markdown."},
                    {"role": "user", "content": prompt}
                ],
                model=settings.AGGREGATION_MODEL,
                temperature=settings.AGGREGATION_TEMPERATURE,
                max_tokens=settings.AGGREGATION_MAX_TOKENS,
                context_length=context_length,
            )
        finally:
            # Выгружаем модель после использования
            self.lm_client.unload_model(settings.AGGREGATION_MODEL)

        # Преобразуем Markdown в HTML
        html_response = markdown.markdown(response, extensions=['extra', 'nl2br'])
        return response, html_response