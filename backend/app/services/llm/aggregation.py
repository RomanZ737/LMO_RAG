"""
Aggregation service.

Выполняет агрегацию результатов поиска через LLM (LM Studio)
и преобразует ответ в HTML для отображения в интерфейсе.

Мультиязычная адаптация (май 2026):
- Использование lang_utils для детекции языка.
- Промпт на русском (ответ всегда на русском).
- Поддержка английских терминов в постобработке.
- Явное указание LLM отвечать на русском языке.
- Выделение чанков с числовым ответом и требование дословного цитирования.
- Классификация запросов для адаптации промпта под тип вопроса.
- Адаптивный динамический порог для фильтрации чанков.
- ChunkRAG (LLM-фильтрация релевантности чанков).
"""

import markdown
import re
import json
import logging
from typing import List, Dict, Any, Optional
from app.clients.lmstudio_sdk_client import LMStudioSDKClient
from app.core.config import settings
from app.core.lang_utils import detect_language
from app.services.chunk_filter import filter_chunks_with_llm

logger = logging.getLogger(__name__)


# ---------- Вспомогательная функция для адаптивного порога ----------
# ---------- Вспомогательная функция для адаптивного порога (с защитой) ----------
def _apply_adaptive_threshold(
    chunks: List[Dict[str, Any]],
    multiplier: float = 0.5,
    min_chunks: int = 5
) -> List[Dict[str, Any]]:
    """
    Применяет адаптивный динамический порог для фильтрации чанков.
    Порог вычисляется как mean_score + multiplier * std_score.
    Если после фильтрации осталось меньше min_chunks, оставляем топ min_chunks по score.
    Если chunks пуст или данные некорректны, возвращает исходный список.
    """
    if not chunks:
        return chunks

    # Проверяем, что все элементы являются словарями и имеют ключ 'score'
    valid = True
    for c in chunks:
        if not isinstance(c, dict):
            valid = False
            break
        if 'score' not in c:
            valid = False
            break

    if not valid:
        print("⚠️ Адаптивный порог: данные некорректны (не словари или нет 'score'), возвращаем исходный список")
        return chunks

    # Извлекаем scores
    scores = [c.get('score', 0) for c in chunks]
    if not scores:
        return chunks

    mean_score = sum(scores) / len(scores)
    if len(scores) > 1:
        variance = sum((s - mean_score) ** 2 for s in scores) / len(scores)
        std_score = variance ** 0.5
    else:
        std_score = 0.0

    threshold = mean_score + multiplier * std_score
    print(f"📊 Адаптивный порог: mean={mean_score:.4f}, std={std_score:.4f}, threshold={threshold:.4f}")

    filtered = [c for c in chunks if c.get('score', 0) >= threshold]
    if len(filtered) < min_chunks and len(chunks) >= min_chunks:
        filtered = sorted(chunks, key=lambda x: x.get('score', 0), reverse=True)[:min_chunks]
        print(f"📊 Адаптивный порог: оставлено {len(filtered)} чанков (минимальное количество)")

    print(f"📊 Адаптивный порог: отфильтровано {len(chunks)} -> {len(filtered)} чанков")
    return filtered


class AggregationService:
    def __init__(self):
        self.lm_client = LMStudioSDKClient()
        self._classification_cache = {}


    # ---------- Классификация запроса ----------
    def _classify_query(self, query: str) -> str:
        """
        Классифицирует запрос по типу с помощью лёгкой LLM.
        Возвращает один из типов:
        - 'numeric' — вопрос про числа/проценты/количество
        - 'procedural' — вопрос про действия/процедуры
        - 'definition' — вопрос про определение термина
        - 'comparative' — вопрос про сравнение
        - 'binary' — вопрос типа "можно ли"
        - 'general' — общий вопрос (по умолчанию)
        """
        # Проверяем кэш
        cache_key = query.lower().strip()
        if cache_key in self._classification_cache:
            return self._classification_cache[cache_key]

        # Сначала пробуем быстрые правила (экономит вызов LLM для очевидных случаев)
        query_lower = query.lower()
        if re.search(r'(сколько|процентов|какой\s+процент|какое\s+количество|диапазон|\d+\s*%)', query_lower):
            result = 'numeric'
            self._classification_cache[cache_key] = result
            return result
        if re.search(r'(можно\s+ли|разрешено\s+ли|допускается\s+ли|верно\s+ли|правда\s+ли)', query_lower):
            result = 'binary'
            self._classification_cache[cache_key] = result
            return result
        if re.search(r'(как\s+(выполнить|сделать|действовать)|порядок|последовательность|процедура|действия)', query_lower):
            result = 'procedural'
            self._classification_cache[cache_key] = result
            return result
        if re.search(r'(что\s+такое|что\s+означает|определение|термин|аббревиатура|что\s+есть)', query_lower):
            result = 'definition'
            self._classification_cache[cache_key] = result
            return result
        if re.search(r'(разница|сравнение|отличие|чем\s+отличается|сравните)', query_lower):
            result = 'comparative'
            self._classification_cache[cache_key] = result
            return result

        # Если не подошло под правила — используем LLM
        classification_prompt = f"""
Ты — классификатор запросов. Определи тип вопроса из списка ниже и ответь только названием типа.

Типы вопросов:
- numeric: вопросы, требующие конкретного числа, процента, количества (например, "сколько", "какой процент", "какая высота")
- procedural: вопросы о действиях, порядке выполнения, последовательности шагов (например, "как выполнить", "какие действия")
- definition: вопросы о значении терминов, аббревиатур, концепций (например, "что такое", "что означает")
- comparative: вопросы о сравнении двух или более объектов (например, "разница", "сравнение")
- binary: вопросы, требующие ответа "да" или "нет" (например, "можно ли", "разрешено ли")
- general: все остальные вопросы, не подходящие под вышеуказанные категории

Вопрос: "{query}"

Тип вопроса:"""

        try:
            # Используем лёгкую модель для классификации
            response = self.lm_client.chat_complete(
                messages=[
                    {"role": "system", "content": "Ты — классификатор запросов. Отвечай только названием типа вопроса."},
                    {"role": "user", "content": classification_prompt}
                ],
                model=settings.CLASSIFICATION_MODEL,
                temperature=settings.CLASSIFICATION_TEMPERATURE,
                max_tokens=settings.CLASSIFICATION_MAX_TOKENS,
                context_length=settings.CLASSIFICATION_CONTEXT_LENGTH,
                reload_if_context_mismatch=True,
            )
            # Извлекаем тип из ответа
            response_clean = response.strip().lower()
            if 'numeric' in response_clean:
                result = 'numeric'
            elif 'procedural' in response_clean:
                result = 'procedural'
            elif 'definition' in response_clean:
                result = 'definition'
            elif 'comparative' in response_clean:
                result = 'comparative'
            elif 'binary' in response_clean:
                result = 'binary'
            else:
                result = 'general'
            self._classification_cache[cache_key] = result
            return result
        except Exception as e:
            print(f"⚠️ Ошибка классификации запроса: {e}, используем тип 'general'")
            result = 'general'
            self._classification_cache[cache_key] = result
            return result

    # ---------- Построение промпта ----------
    def _build_prompt(
        self,
        query: str,
        results: List[Dict[str, Any]],
        workspace_descriptions: List[str],
        search_type: str,
        question_type: str = 'general',
    ) -> str:
        """
        Формирует промпт для LLM на русском языке.
        Возвращает строку с промптом. В случае ошибки возвращает сообщение об ошибке.
        """
        try:
            # Проверка на пустые результаты
            if not results:
                return "Нет результатов для формирования ответа."

            workspaces_text = ""
            for i, desc in enumerate(workspace_descriptions, start=1):
                workspaces_text += f"{i}. {desc if desc else 'Неизвестное хранилище'}\n"

            results_text = ""
            punkt_numbers = set()
            punkt_pattern = re.compile(r'(?:(?:пункт|п\.|item|section|paragraph)\s*)?(\d{1,3})[\.\)]', re.IGNORECASE)

            # Проверяем, есть ли в результатах чанк с числовым ответом (проценты или число с %)
            numeric_chunks = []
            for item in results:
                text = item.get("text", "")
                if re.search(r'\b\d+\s*%', text) or re.search(r'\b\d+\.?\d*\s*percent', text, re.IGNORECASE):
                    numeric_chunks.append(item)

            if numeric_chunks:
                numeric_chunks.sort(key=lambda x: x.get('score', 0), reverse=True)

            for idx, item in enumerate(results, start=1):
                try:
                    meta = item.get("metadata", {}) or {}
                    text = item.get("text", "") or ""
                    score = item.get("score", 0)
                    page_start = meta.get("page_start")
                    page_end = meta.get("page_end")
                    section = meta.get("section_title", "") or ""
                    doc_title = meta.get("document_title", "") or ""
                    revision_id = meta.get("revision_id")

                    punkt_num = ""
                    match = punkt_pattern.search(text[:200])
                    if match:
                        punkt_num = match.group(1)
                        punkt_numbers.add(punkt_num)
                    elif section:
                        match_section = punkt_pattern.search(section)
                        if match_section:
                            punkt_num = match_section.group(1)
                            punkt_numbers.add(punkt_num)

                    pdf_link = f"/static/pdfjs/web/viewer.html?file=/pdf-proxy/{revision_id}&page={page_start}&search={text[:200]}" if revision_id and page_start else "#"

                    is_numeric = False
                    if numeric_chunks and item is numeric_chunks[0] and (re.search(r'\b\d+\s*%', text) or re.search(r'\b\d+\.?\d*\s*percent', text, re.IGNORECASE)):
                        is_numeric = True

                    prefix = ""
                    if is_numeric:
                        prefix = "⭐⭐⭐ ПРЯМОЙ ЧИСЛОВОЙ ОТВЕТ (используй как основной источник) ⭐⭐⭐ "

                    results_text += f"{idx}. {prefix}"
                    if punkt_num:
                        results_text += f"Пункт {punkt_num}. "
                    results_text += f"Текст: {text}\n"
                    results_text += f"   Оценка: {score:.4f}\n"
                    results_text += f"   Документ: {doc_title}\n"
                    results_text += f"   Страницы: {page_start}-{page_end}\n"
                    results_text += f"   Раздел: {section}\n"
                    results_text += f"   Ссылка: {pdf_link}\n\n"
                except Exception as e:
                    print(f"⚠️ Ошибка при обработке чанка {idx}: {e}")
                    continue

            allowed_punkts = ", ".join(sorted(punkt_numbers, key=int)) if punkt_numbers else "неизвестны"

            # Формируем инструкцию о числовом ответе, если есть
            numeric_instruction = ""
            if numeric_chunks:
                best = numeric_chunks[0]
                excerpt = best.get("text", "")[:500] or "текст не доступен"
                numeric_instruction = f"""
**ВАЖНОЕ УКАЗАНИЕ:** В результатах есть чанк, который содержит прямой числовой ответ на вопрос. Это чанк с текстом (фрагмент):
{excerpt}

**ТЫ ОБЯЗАН:** начать ответ с дословной цитаты из этого чанка. Не перефразируй, не добавляй своих слов. Если в цитате есть число (например, 70%), используй его без изменений. После цитаты можешь добавить пояснение, но оно должно строго соответствовать цитате. Не смешивай этот чанк с другими, если они противоречат ему.
"""

            # Тип-специфичные инструкции
            type_instructions_map = {
                'numeric': """
**СПЕЦИАЛЬНЫЕ ПРАВИЛА ДЛЯ ЧИСЛОВЫХ ВОПРОСОВ:**
- Ты ОБЯЗАН найти в результатах чанк с числовым значением (процентом, количеством и т.д.).
- Начни ответ с дословной цитаты этого чанка, содержащей число. Если в результатах есть несколько значений, не смешивай понятия, отдели какое сило к какой сущности относится.
- Если число указано в виде диапазона — укажи диапазон.
- Не добавляй интерпретаций, не меняй число.
""",
                'procedural': """
**СПЕЦИАЛЬНЫЕ ПРАВИЛА ДЛЯ ПРОЦЕДУРНЫХ ВОПРОСОВ:**
- Структурируй ответ в виде пошаговой инструкции или нумерованного списка.
- Каждый шаг должен сопровождаться цитатой из результатов и если уместно краткой дополнительной информацией по каждому шагу
- Укажи документ, главу, номер пункта и страницу для каждого шага.
- **ОБЯЗАТЕЛЬНО перечисли ВСЕ действия/обязанности, которые упоминаются в результатах, не пропуская ни одной. Если обязанности сгруппированы по разделам (например, общие обязанности, обязанности старшего инструктора), сгруппируй их соответственно.**
""",
                'definition': """
**СПЕЦИАЛЬНЫЕ ПРАВИЛА ДЛЯ ВОПРОСОВ-ОПРЕДЕЛЕНИЙ:**
- Начни с чёткого определения термина, используя дословную цитату из результатов.
- Укажи источник (номер пункта, страницу).
- Если есть несколько определений, приведи все.
""",
                'comparative': """
**СПЕЦИАЛЬНЫЕ ПРАВИЛА ДЛЯ СРАВНИТЕЛЬНЫХ ВОПРОСОВ:**
- Сравни объекты, указав их сходства и различия.
- Используй таблицу или структурированный список для наглядности.
- Каждое отличие должно подтверждаться цитатой из результатов.
""",
                'binary': """
**СПЕЦИАЛЬНЫЕ ПРАВИЛА ДЛЯ ВОПРОСОВ "ДА/НЕТ":**
- Начни ответ с чёткого "Да" или "Нет".
- Затем приведи обоснование с цитатами из результатов.
- Если ответ зависит от условий — перечисли все условия.
- Добавь уместные комментарии основываясь на источнике данных об ответе на вопрос.
""",
                'general': """
**ОБЩИЕ ПРАВИЛА:**
- Дай полный и структурированный ответ на основе результатов.
- Используй цитаты для подтверждения ключевых фактов.
- Если информации недостаточно — укажи это.
- **Если вопрос требует перечисления (например, обязанности, шаги, критерии), перечисли ВСЕ элементы, найденные в результатах, без пропусков.**
"""
            }
            type_instructions = type_instructions_map.get(question_type, type_instructions_map['general'])

            prompt = f"""
**ВАЖНО: ОТВЕЧАЙ ТОЛЬКО НА РУССКОМ ЯЗЫКЕ. НЕ ИСПОЛЬЗУЙ ДРУГИЕ ЯЗЫКИ (английский, китайский и т.д.).**

Ты — ассистент по авиационной документации. Твоя задача — обработать результаты поиска и дать связный, точный ответ на вопрос пользователя.

**ОТВЕТ ДОЛЖЕН БЫТЬ НА РУССКОМ ЯЗЫКЕ**, даже если запрос или документы на английском.
**Технические термины (например, speedbrakes, ETOPS, FCOM) оставляй в оригинале (на английском)** — не переводи их, если они не имеют устоявшегося русскоязычного эквивалента. Если термин встречается впервые, можно дать краткое пояснение в скобках.

{numeric_instruction}

{type_instructions}

**КРИТИЧЕСКИ ВАЖНО:**
1. **ОТВЕЧАЙ ТОЛЬКО НА ОСНОВЕ ПРЕДОСТАВЛЕННЫХ РЕЗУЛЬТАТОВ.** Не используй свои знания о правилах, если они не упомянуты в результатах.
2. **НЕ ПРИДУМЫВАЙ И НЕ ДОБАВЛЯЙ** пункты, правила или условия, которых нет в результатах поиска.
3. **ЦИТИРУЙ ДОСЛОВНО** — если в результатах есть точная формулировка ответа, выпиши её дословно с указанием номера пункта и страницы. Если в одном предложении содержатся несколько условий через «или» или «и», цитируй это предложение целиком, чтобы не потерять ни одно из них.
4. **ЕСЛИ В РЕЗУЛЬТАТАХ ЕСТЬ ПРЯМОЙ ОТВЕТ** — начинай с него, не пиши "нет прямого ответа". В первую очередь используй чанк, помеченный как ПРЯМОЙ ЧИСЛОВОЙ ОТВЕТ.
5. **В ПРЕДОСТАВЛЕННЫХ РЕЗУЛЬТАТАХ СОДЕРЖАТСЯ ПУНКТЫ: {allowed_punkts}.** Если в твоём ответе будет упоминаться пункт, которого нет в этом списке — это ошибка.
6. **НЕ ИСПОЛЬЗУЙ** пункты, которых нет в результатах, даже если они кажутся логичными.
7. **ПЕРЕЧИСЛИ ВСЕ АЛЬТЕРНАТИВНЫЕ УСЛОВИЯ, СОЕДИНЁННЫЕ СОЮЗАМИ "ИЛИ", "А ТАКЖЕ" И Т.П.** Не выбирай одно условие как «главное». Полнота ответа критична.

**Результаты поиска:**
{results_text}

**Вопрос пользователя:**
"{query}"

**Формат ответа:**
- Если в результатах есть прямой ответ, начни с него.
- Основная часть с пунктами в виде списка.
- Каждый пункт должен сопровождаться цитатой из результатов и ссылкой на источник (номер пункта, страница).
- Не добавляй комментариев "похоже", "вероятно" — только факты из результатов.
- Если в результатах есть дословные формулировки, используй их.
- **Пример для случая с альтернативами:**  
  *«Аэродром категории B может быть выбран как запасной, если:  
    • экипаж имеет действующую квалификацию, **или**  
    • с экипажем проведена предварительная подготовка не более 12 месяцев назад.»*  
  В таком случае оба пункта обязательны к включению.

**ОТВЕЧАЙ СТРОГО НА РУССКОМ ЯЗЫКЕ. ЕСЛИ ТЫ ОТВЕТИШЬ НА ДРУГОМ ЯЗЫКЕ, ЭТО БУДЕТ ОШИБКОЙ.**
"""
            return prompt

        except Exception as e:
            import traceback
            print(f"❌ Ошибка в _build_prompt: {e}\n{traceback.format_exc()}")
            return f"Ошибка при формировании промпта: {str(e)}. Пожалуйста, попробуйте другой запрос."

    # ---------- Расчёт длины контекста ----------
    def _calculate_context_length(self, prompt: str) -> int:
        """
        Вычисляет необходимую длину контекста для модели агрегации.
        """
        if not prompt:
            return getattr(settings, 'AGGREGATION_MAX_CONTEXT_LIMIT', 65536)
        tokens_estimate = len(prompt) // 4
        required = int(tokens_estimate * settings.AGGREGATION_CONTEXT_FACTOR)
        required += settings.AGGREGATION_MAX_TOKENS
        max_allowed = getattr(settings, 'AGGREGATION_MAX_CONTEXT_LIMIT', 65536)
        return min(required, max_allowed)

    # ---------- Постобработка ответа ----------
    def _post_process_response(self, response: str, results: List[Dict[str, Any]]) -> str:
        """
        Пост-обработка ответа LLM: удаляет упоминания пунктов, которых нет в результатах.
        Поддерживает русские и английские обозначения пунктов.
        """
        punkt_numbers = set()
        punkt_pattern = re.compile(r'(?:(?:пункт|п\.|item|section|paragraph)\s*)?(\d{1,3})[\.\)]', re.IGNORECASE)
        for item in results:
            text = item.get("text", "")
            meta = item.get("metadata", {})
            section = meta.get("section_title", "")
            combined = f"{text} {section}"
            matches = punkt_pattern.findall(combined)
            for m in matches:
                punkt_numbers.add(m)

        if not punkt_numbers:
            return response

        pattern = re.compile(r'(?:пункт|п\.|item|section|paragraph)\s*(\d{1,3})', re.IGNORECASE)
        found = pattern.findall(response)
        if found:
            invalid = [p for p in found if p not in punkt_numbers]
            if invalid:
                lines = response.split('\n')
                new_lines = []
                for line in lines:
                    if any(re.search(rf'(?:пункт|п\.|item|section|paragraph)\s*{inv}', line, re.IGNORECASE) for inv in invalid):
                        continue
                    new_lines.append(line)
                response = '\n'.join(new_lines)

        return response

    # ---------- Основной метод агрегации ----------
    def aggregate(
        self,
        query: str,
        results: List[Dict[str, Any]],
        workspace_descriptions: Optional[List[str]] = None,
        search_type: str = "hybrid",
    ) -> tuple[str, str]:
        if not results:
            return "Нет результатов для агрегации.", "Нет результатов для агрегации."

        # Определяем язык запроса (нужен для ChunkRAG и классификации)
        query_lang = detect_language(query)

        # ---- 1. Адаптивный динамический порог ----
        if getattr(settings, 'ENABLE_ADAPTIVE_THRESHOLD', True):
            print("📊 Применяем адаптивный динамический порог (ENABLE_ADAPTIVE_THRESHOLD=True)")
            try:
                results = _apply_adaptive_threshold(
                    results,
                    multiplier=getattr(settings, 'ADAPTIVE_THRESHOLD_MULTIPLIER', 0.5),
                    min_chunks=getattr(settings, 'ADAPTIVE_MIN_CHUNKS', 5)
                )
                if not results:
                    return "В результатах нет чанков с достаточной релевантностью для ответа.", "В результатах нет чанков с достаточной релевантностью для ответа."
            except Exception as e:
                print(f"⚠️ Ошибка в адаптивном пороге: {e}")
                # fallback: оставляем все чанки
                print("⚠️ Используем все чанки (fallback)")
        else:
            print("📊 Используем фиксированный порог (ENABLE_ADAPTIVE_THRESHOLD=False)")
            min_score = getattr(settings, 'AGGREGATION_MIN_SCORE', 0.01)
            if min_score > 0:
                results = [r for r in results if r.get('score', 0) >= min_score]
                print(
                    f"🔍 Фильтрация агрегации по score (фиксированный порог): осталось {len(results)} чанков (>= {min_score})")
                if not results:
                    return "В результатах нет чанков с достаточной релевантностью для ответа.", "В результатах нет чанков с достаточной релевантностью для ответа."

        # ---- 2. ChunkRAG (LLM-фильтрация) ----
        if getattr(settings, 'ENABLE_CHUNK_RAG', True):
            print("🧠 ChunkRAG включён (ENABLE_CHUNK_RAG=True)")
            max_chunks_for_chunkrag = getattr(settings, 'CHUNK_RAG_MAX_CHUNKS', 15)
            if len(results) > max_chunks_for_chunkrag:
                results = results[:max_chunks_for_chunkrag]
                print(f"🧠 ChunkRAG: ограничено до {len(results)} чанков для LLM-фильтрации")

            # Используем общую функцию
            results = filter_chunks_with_llm(
                results,
                query,
                query_lang,
                lm_client=self.lm_client,
                max_chunks=max_chunks_for_chunkrag
            )

            if not results:
                return "В результатах нет релевантных чанков для ответа на вопрос.", "В результатах нет релевантных чанков для ответа на вопрос."
        # ---- 3. Ограничение количества чанков для основной LLM ----
        max_chunks = getattr(settings, 'AGGREGATION_MAX_CHUNKS', 30)
        if len(results) > max_chunks:
            results = sorted(results, key=lambda x: x.get('score', 0), reverse=True)[:max_chunks]

        workspace_descriptions = workspace_descriptions or []

        # ---- 4. Классификация запроса ----
        question_type = 'general'
        if getattr(settings, 'ENABLE_QUERY_CLASSIFICATION', True):
            try:
                question_type = self._classify_query(query)
                if question_type is None:
                    question_type = 'general'
                    print("📊 Тип вопроса: general (fallback)")
                else:
                    print(f"📊 Тип вопроса: {question_type}")
            except Exception as e:
                print(f"⚠️ Ошибка классификации: {e}, используем general")
                question_type = 'general'

        # ---- 5. Построение промпта и вызов агрегации ----
        try:
            prompt = self._build_prompt(query, results, workspace_descriptions, search_type, question_type)
            if prompt is None:
                prompt = "Не удалось сформировать промпт для агрегации. Пожалуйста, попробуйте другой запрос."
                print("⚠️ Промпт был None, использован fallback")
            print(f"📝 Промпт (первые 500 символов): {prompt[:500]}...")
            context_length = self._calculate_context_length(prompt)
            print(f"📊 Рассчитанный контекст: {context_length} токенов")

            system_message = (
                "Ты – строгий цитатный помощник, который отвечает ТОЛЬКО на основе предоставленных результатов поиска. "
                "Твоя задача – извлекать из результатов прямые цитаты и пересказывать их, не добавляя своих интерпретаций. "
                "Если в результатах есть число (например, 70%), ты обязан использовать его и не менять. "
                "Не придумывай фактов, которых нет в результатах. Не упоминай пункты, которых нет в результатах. "
                "Ты должен извлекать **все** факты из результатов, включая все альтернативные варианты (условия с «или», «а также»), "
                "даже если они кажутся избыточными. Полнота важнее краткости. Перечисляй все условия без пропусков. "
                "**ОТВЕЧАЙ СТРОГО НА РУССКОМ ЯЗЫКЕ.** Технические термины оставляй на английском языке (в оригинале). "
                "НЕ ИСПОЛЬЗУЙ ДРУГИЕ ЯЗЫКИ (китайский, немецкий и т.д.) – только русский."
            )

            response = self.lm_client.chat_complete(
                messages=[
                    {"role": "system", "content": system_message},
                    {"role": "user", "content": prompt}
                ],
                model=settings.AGGREGATION_MODEL,
                temperature=settings.AGGREGATION_TEMPERATURE,
                max_tokens=settings.AGGREGATION_MAX_TOKENS,
                context_length=context_length,
            )
            print(f"💬 Ответ LLM (первые 200 символов): {response[:200]}...")
        except Exception as e:
            import traceback
            error_msg = f"Ошибка при генерации ответа: {str(e)}\n{traceback.format_exc()}"
            print(error_msg)
            return f"Ошибка при генерации ответа: {str(e)}", f"<p>Ошибка при генерации ответа: {str(e)}</p>"

        response = self._post_process_response(response, results)

        try:
            html_response = markdown.markdown(response, extensions=['extra', 'nl2br'])
        except Exception as e:
            return response, f"<pre>{response}</pre>"

        return response, html_response