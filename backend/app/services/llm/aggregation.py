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
            # Формируем правильную ссылку: без слеша после revision_id, параметры через &
            pdf_link = f"/static/pdfjs/web/viewer.html?file=/pdf-proxy/{revision_id}&page={page_start}&search={text[:200]}" if revision_id and page_start else "#"

            results_text += f"{idx}. Текст: {text}\n"
            results_text += f"   Оценка: {score:.4f}\n"
            results_text += f"   Документ: {doc_title}\n"
            results_text += f"   Страницы: {page_start}-{page_end}\n"
            results_text += f"   Раздел: {section}\n"
            results_text += f"   Ссылка: {pdf_link}\n\n"

        prompt = f"""
Ты — ассистент по авиационной документации. Твоя задача — обработать результаты поиска и дать связный, точный ответ на вопрос пользователя.

**ВАЖНО:** 
1. Если вопрос требует подсчёта (например, «сколько», «какое количество», «как часто»), ты должен:
   - Вычислить это число на основе предоставленных результатов.
   - Указать, по каким критериям ты считал (например, количество уникальных документов, общее количество упоминаний, количество страниц).
   - Если точный подсчёт невозможен, объясни, почему (например, «в результатах есть дубли, точное число определить нельзя»).
2. Если вопрос фактологический — дай чёткий ответ, подкреплённый источниками.
3. Структурируй ответ: краткое вступление, основная часть с пунктами или списками, заключение (если нужно).
4. Всегда указывай источники: название документа, номер страницы, раздел.
5. Избегай дублирования — если несколько источников содержат одинаковую информацию, объедини их в один пункт с указанием всех источников.
6. **При формировании ссылок на PDF используй следующий формат:**
   `/static/pdfjs/web/viewer.html?file=/pdf-proxy/{{revision_id}}&page={{page}}&search={{текст}}`
   (Обрати внимание: после revision_id нет слеша, а параметры разделяются через `&`)

**Результаты поиска:**
{results_text}

**Вопрос пользователя:**
"{query}"

Ответ должен быть:
- **Прямым** — начинай с ответа на вопрос.
- **Обоснованным** — подтверждай каждый факт ссылкой на источник.
- **Читабельным** — используй Markdown (заголовки, списки, жирный шрифт).
- **Полным** — ответ должен быть полным и информативным.
- **Детализированным** — ответ должен быть детализированным, включать все важные детали из результатов поиска.
- **Не используй LaTeX-разметку** для формул. Вместо этого пиши формулы обычным текстом, например: "Суммарное топливо = TAXI/APU FUEL + TRIP FUEL + RTE RES + ALTN FUEL + FINAL RES".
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

        # Ограничиваем количество чанков для LLM (максимум 30, чтобы не перегружать)
        try:
            max_chunks = getattr(settings, 'AGGREGATION_MAX_CHUNKS', 30)
            if len(results) > max_chunks:
                results = sorted(results, key=lambda x: x.get('score', 0), reverse=True)[:max_chunks]
        except Exception as e:
            print(f"⚠️ Ошибка при ограничении чанков: {e}")

        workspace_descriptions = workspace_descriptions or []

        try:
            # Модель будет автоматически загружена внутри lm_client.chat_complete
            # (используется _get_or_load_model, которая кеширует загрузку)
            prompt = self._build_prompt(query, results, workspace_descriptions, search_type)
            context_length = self._calculate_context_length(prompt)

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
        except Exception as e:
            import traceback
            error_msg = f"Ошибка при генерации ответа: {str(e)}\n{traceback.format_exc()}"
            print(error_msg)
            return f"Ошибка при генерации ответа: {str(e)}", f"<p>Ошибка при генерации ответа: {str(e)}</p>"

        # Преобразуем Markdown в HTML
        try:
            html_response = markdown.markdown(response, extensions=['extra', 'nl2br'])
        except Exception as e:
            return response, f"<pre>{response}</pre>"

        return response, html_response