"""
Glossary Extractor (гибридный: NLP + LLM) — адаптирован для авиационной документации.

Использует spaCy (если доступен) для извлечения именных групп и аббревиатур,
а затем локальную LLM для уточнения и генерации кратких определений.
Поддерживает русский и английский языки.

Алгоритм:
1. Извлечение текста.
2. NLP-обработка (spaCy):
   - Токенизация, POS-теггинг, NER.
   - Извлечение именных групп (существительные + прилагательные).
   - Извлечение аббревиатур (включая формат "ABC" + "Definition" без пробела).
   - Поиск предложений-определений (с маркерами "это", "называется", "is", "means").
3. LLM-уточнение:
   - Проверка кандидатов.
   - Генерация краткого определения (не более 20 слов).
   - Игнорирование шума (номера, даты, ссылки, служебные фразы).
4. Пост-обработка:
   - Дедупликация.
   - Фильтрация по длине и стоп-словам.
   - Обрезка до первого предложения.
5. Возврат глоссария в формате {термин: определение}.
"""

import re
import json
import logging
from typing import Dict, List, Optional, Tuple, Any
from pathlib import Path

# Попытка импорта spaCy
try:
    import spacy
    # Загружаем модели для английского и русского
    nlp_en = spacy.load("en_core_web_sm")
    try:
        nlp_ru = spacy.load("ru_core_news_sm")
    except OSError:
        # Если нет русской модели, используем английскую (хуже, но работает)
        nlp_ru = nlp_en
    HAS_SPACY = True
    print("✅ spaCy загружен, NLP-обработка доступна")
except ImportError:
    HAS_SPACY = False
    print("⚠️ spaCy не установлен, используется только regex-метод")

from app.clients.lmstudio_sdk_client import get_client
from app.core.config import settings
from app.core.lang_utils import detect_language

logger = logging.getLogger(__name__)


class GlossaryExtractor:
    def __init__(self, use_llm: bool = True):
        self.use_llm = use_llm and getattr(settings, 'ENABLE_GLOSSARY_LLM', True)
        self.lm_client = get_client() if self.use_llm else None
        self.max_candidates = 500          # уменьшено для снижения шума
        self.min_term_len = 2
        self.max_term_len = 50
        self.min_def_len = 5
        self.max_def_len = 200

        # Стоп-слова для фильтрации
        self.stop_phrases_ru = {
            'в', 'на', 'с', 'по', 'из', 'от', 'для', 'без', 'через', 'когда', 'где',
            'как', 'что', 'это', 'если', 'то', 'или', 'и', 'а', 'но', 'да', 'нет',
            'за', 'под', 'над', 'около', 'перед', 'после', 'во', 'до', 'при', 'об',
            'же', 'ли', 'бы', 'только', 'даже', 'уже', 'ещё', 'вот'
        }
        self.stop_phrases_en = {
            'a', 'an', 'the', 'at', 'on', 'in', 'of', 'to', 'for', 'with', 'without',
            'by', 'from', 'up', 'down', 'off', 'over', 'under', 'through', 'between',
            'among', 'into', 'during', 'within', 'upon', 'toward', 'than', 'so',
            'both', 'each', 'few', 'more', 'most', 'other', 'some', 'such', 'no',
            'nor', 'not', 'only', 'own', 'same', 'then', 'there', 'when', 'where',
            'while', 'why', 'will', 'would', 'could', 'should', 'might', 'must'
        }

    def extract_from_text(self, text: str) -> Dict[str, Any]:
        """
        Основной метод: извлекает глоссарий из текста.
        Возвращает {'glossary': {термин: определение}, 'language': 'ru'|'en'}
        """
        if not text or len(text) < 100:
            return {'glossary': {}, 'language': 'en'}

        lang = detect_language(text)
        print(f"🔍 Извлечение глоссария (язык: {lang})")

        candidates = self._extract_candidates(text, lang)
        if not candidates:
            print("ℹ️ Кандидатов не найдено")
            return {'glossary': {}, 'language': lang}

        print(f"🔍 Найдено {len(candidates)} кандидатов")

        if self.use_llm and candidates:
            glossary = self._refine_with_llm(candidates, text, lang)
        else:
            glossary = self._filter_candidates(candidates)

        glossary = self._post_process(glossary)

        print(f"✅ Извлечено {len(glossary)} терминов")
        return {'glossary': glossary, 'language': lang}

    def extract_from_pdf(self, pdf_path: Path) -> Dict[str, str]:
        """
        Извлекает глоссарий из PDF-файла.
        Сначала извлекает текст, затем передаёт его в extract_from_text.
        """
        if not pdf_path.exists():
            print(f"❌ PDF не найден: {pdf_path}")
            return {}

        # Извлекаем текст из PDF
        try:
            import pdfplumber
            text = ""
            with pdfplumber.open(pdf_path) as pdf:
                for page in pdf.pages:
                    page_text = page.extract_text()
                    if page_text:
                        text += page_text + "\n"
        except ImportError:
            print("⚠️ pdfplumber не установлен, используем PyMuPDF")
            try:
                import fitz  # PyMuPDF
                doc = fitz.open(pdf_path)
                for page in doc:
                    text += page.get_text()
            except ImportError:
                print("❌ Ни pdfplumber, ни PyMuPDF не установлены")
                return {}
        except Exception as e:
            print(f"⚠️ Ошибка при извлечении текста из PDF: {e}")
            return {}

        if not text:
            print("⚠️ Текст из PDF не извлечён")
            return {}

        # Передаём текст в основной метод
        return self.extract_from_text(text)
    # ============================================================
    # Шаг 1: Извлечение кандидатов
    # ============================================================

    def _extract_candidates(self, text: str, lang: str) -> List[Dict]:
        """
        Комбинирует NLP (spaCy) и regex для извлечения кандидатов.
        """
        candidates = []
        # Если spaCy доступен, используем его
        if HAS_SPACY:
            candidates.extend(self._extract_candidates_nlp(text, lang))
        # Всегда добавляем результаты regex (они могут найти то, что пропустил spaCy)
        regex_candidates = self._extract_candidates_regex(text, lang)
        candidates.extend(regex_candidates)

        # Дедупликация по term (сохраняем первый встреченный)
        seen = {}
        unique = []
        for c in candidates:
            term = c.get("term", "").strip().lower()
            if term and term not in seen:
                seen[term] = True
                unique.append(c)
        candidates = unique

        # Сортируем: сначала аббревиатуры, затем остальные (чем короче термин, тем выше приоритет)
        candidates.sort(key=lambda x: (0 if x.get("type") == "abbreviation" else 1, len(x["term"])))
        # Ограничиваем количество
        if len(candidates) > self.max_candidates:
            candidates = candidates[:self.max_candidates]

        return candidates

    # ---------- NLP-извлечение ----------

    def _extract_candidates_nlp(self, text: str, lang: str) -> List[Dict]:
        """
        Извлекает кандидаты с помощью spaCy.
        """
        if not HAS_SPACY:
            return []

        candidates = []
        nlp = nlp_ru if lang == 'ru' else nlp_en

        # Ограничиваем текст для производительности
        max_chars = 300000
        if len(text) > max_chars:
            text = text[:max_chars]

        doc = nlp(text)

        # 1. Именные группы (существительные + прилагательные)
        for chunk in doc.noun_chunks:
            term = chunk.text.strip()
            if not self._is_valid_term(term, lang):
                continue
            # Ищем определение в контексте
            definition = self._extract_definition_from_context(term, chunk.sent.text, lang)
            candidates.append({
                "term": term,
                "definition": definition,
                "context": chunk.sent.text[:500],
                "type": "noun_phrase"
            })

        # 2. Аббревиатуры (включая формат "ABC" + "Definition" без пробела)
        # Ищем шаблоны: (ABC), ABC (расшифровка), ABC — расшифровка, ABC расшифровка
        abbrev_patterns = [
            r'\(([A-ZА-Я]{2,})\)',
            r'([A-ZА-Я]{2,})\s*\(([^)]+)\)',
            r'([A-ZА-Я]{2,})\s*[-—]\s*([^.\n]+)',
            # Дополнительный паттерн для формата "ABC" + "Definition" (без пробела)
            r'([A-ZА-Я]{2,})([A-Za-zА-Яа-я][^\s]+)',
        ]
        for pattern in abbrev_patterns:
            matches = re.findall(pattern, text, re.IGNORECASE)
            for match in matches:
                if isinstance(match, tuple):
                    if len(match) == 2:
                        abbrev, definition = match
                    else:
                        continue
                else:
                    abbrev = match
                    definition = self._find_abbrev_definition(abbrev, text)
                    if not definition:
                        continue
                term = abbrev.strip()
                def_text = definition.strip()
                if len(term) < 2 or len(term) > 10:
                    continue
                if def_text and len(def_text) > self.min_def_len:
                    candidates.append({
                        "term": term,
                        "definition": def_text,
                        "context": "",
                        "type": "abbreviation"
                    })

        # 3. Предложения-определения
        definition_markers_ru = ['это', 'называется', 'представляет собой', 'означает', '— это', '- это']
        definition_markers_en = ['is', 'means', 'refers to', 'called', 'defined as', '— is']
        markers = definition_markers_ru if lang == 'ru' else definition_markers_en

        for sent in doc.sents:
            sent_text = sent.text
            if any(marker in sent_text.lower() for marker in markers):
                term, definition = self._extract_term_from_definition_sentence(sent, lang)
                if term and definition and len(term) >= self.min_term_len:
                    candidates.append({
                        "term": term,
                        "definition": definition,
                        "context": sent_text[:500],
                        "type": "definition_sentence"
                    })

        return candidates

    def _extract_table_abbreviations(self, text: str) -> List[Dict]:
        """
        Извлекает аббревиатуры из табличного формата:
        B/C or BCRSBack Course
        BAROBarometric
        BAT/BATTBattery
        """
        candidates = []

        # Паттерн для "B/C or BCRSBack Course" → "B/C" и "Back Course"
        pattern1 = r'([A-ZА-Я\/]{2,})\s+(?:or\s+)?([A-Z][a-z]+[^\s]*)'
        matches = re.findall(pattern1, text, re.IGNORECASE)
        for term, definition in matches:
            term_clean = term.strip()
            def_clean = definition.strip()
            if 2 <= len(term_clean) <= 10 and len(def_clean) > 3:
                candidates.append({
                    "term": term_clean,
                    "definition": def_clean,
                    "context": "",
                    "type": "abbreviation"
                })

        # Паттерн для "BAROBarometric" → "BARO" и "Barometric"
        pattern2 = r'([A-ZА-Я]{2,})([A-Z][a-z]+[^\s]*)'
        matches = re.findall(pattern2, text, re.IGNORECASE)
        for term, definition in matches:
            term_clean = term.strip()
            def_clean = definition.strip()
            if 2 <= len(term_clean) <= 10 and len(def_clean) > 3:
                candidates.append({
                    "term": term_clean,
                    "definition": def_clean,
                    "context": "",
                    "type": "abbreviation"
                })

        # Паттерн для "BAT/BATTBattery" → "BAT/BATT" и "Battery"
        pattern3 = r'([A-ZА-Я\/]{2,})([A-ZА-Я]{2,})([A-Z][a-z]+[^\s]*)'
        matches = re.findall(pattern3, text, re.IGNORECASE)
        for term1, term2, definition in matches:
            term_clean = f"{term1}/{term2}"
            def_clean = definition.strip()
            if len(term_clean) <= 10 and len(def_clean) > 3:
                candidates.append({
                    "term": term_clean,
                    "definition": def_clean,
                    "context": "",
                    "type": "abbreviation"
                })

        return candidates

    def _extract_candidates(self, text: str, lang: str) -> List[Dict]:
        """
        Комбинирует NLP (spaCy) и regex для извлечения кандидатов.
        Приоритет — табличные аббревиатуры.
        """
        candidates = []

        # 1. СНАЧАЛА извлекаем табличные аббревиатуры (приоритет)
        table_candidates = self._extract_table_abbreviations(text)
        candidates.extend(table_candidates)
        print(f"🔍 Извлечено {len(table_candidates)} табличных аббревиатур")

        # 2. Затем NLP (spaCy) — именные группы
        if HAS_SPACY:
            nlp_candidates = self._extract_candidates_nlp(text, lang)
            candidates.extend(nlp_candidates)
            print(f"🔍 Извлечено {len(nlp_candidates)} кандидатов через spaCy")

        # 3. Затем остальные regex (для пар "термин — определение")
        regex_candidates = self._extract_candidates_regex(text, lang)
        candidates.extend(regex_candidates)
        print(f"🔍 Извлечено {len(regex_candidates)} кандидатов через regex")

        # 4. Дедупликация по term (сохраняем первый встреченный)
        seen = {}
        unique = []
        for c in candidates:
            term = c.get("term", "").strip().lower()
            if term and term not in seen:
                seen[term] = True
                unique.append(c)
        candidates = unique
        print(f"🔍 После дедупликации: {len(candidates)} кандидатов")

        # 5. Сортируем: сначала аббревиатуры (чем короче, тем лучше), затем остальные
        candidates.sort(key=lambda x: (
            0 if x.get("type") == "abbreviation" else 1,
            len(x["term"])
        ))

        # 6. Ограничиваем: берём только аббревиатуры (заглавные, 2-8 символов)
        abbrev_candidates = [
            c for c in candidates
            if c.get("type") == "abbreviation"
               and len(c["term"]) >= 2
               and len(c["term"]) <= 8
               and c["term"].isupper()  # только заглавные буквы
        ]
        other_candidates = [c for c in candidates if c.get("type") != "abbreviation"]

        # Если аббревиатур мало, добираем из других
        if len(abbrev_candidates) < 20:
            candidates = abbrev_candidates + other_candidates[:50 - len(abbrev_candidates)]
        else:
            candidates = abbrev_candidates[:50]

        print(f"🔍 Отобрано {len(candidates)} кандидатов (из них {len(abbrev_candidates)} аббревиатур)")
        return candidates

    # ---------- Regex-извлечение (fallback и дополнение) ----------

    def _extract_candidates(self, text: str, lang: str) -> List[Dict]:
        """
        Комбинирует NLP (spaCy) и regex для извлечения кандидатов.
        Приоритет — аббревиатуры.
        """
        candidates = []

        # 1. Извлекаем аббревиатуры (приоритет)
        if HAS_SPACY:
            candidates.extend(self._extract_candidates_nlp(text, lang))
        regex_candidates = self._extract_candidates_regex(text, lang)
        candidates.extend(regex_candidates)

        # 2. Дедупликация
        seen = {}
        unique = []
        for c in candidates:
            term = c.get("term", "").strip().lower()
            if term and term not in seen:
                seen[term] = True
                unique.append(c)
        candidates = unique

        # 3. Сортируем: сначала аббревиатуры (чем короче, тем лучше), затем остальные
        candidates.sort(key=lambda x: (
            0 if x.get("type") == "abbreviation" else 1,
            len(x["term"])
        ))

        # 4. Ограничиваем: берём топ-50 только из аббревиатур
        abbrev_candidates = [c for c in candidates if c.get("type") == "abbreviation"]
        other_candidates = [c for c in candidates if c.get("type") != "abbreviation"]

        # Если аббревиатур мало, добираем из других
        if len(abbrev_candidates) < 30:
            candidates = abbrev_candidates + other_candidates[:50 - len(abbrev_candidates)]
        else:
            candidates = abbrev_candidates[:50]
        # Специальный паттерн для вашего формата "B/C or BCRSBack Course"
        pattern_tabular = r'([A-ZА-Я\/]{2,})\s+(?:or\s+)?([A-Za-zА-Яа-я][^\s]+)'
        for match in re.finditer(pattern_tabular, text, re.IGNORECASE):
            term = match.group(1).strip()
            definition = match.group(2).strip()
            if 2 <= len(term) <= 15 and len(definition) > 3:
                candidates.append({
                    "term": term,
                    "definition": definition,
                    "context": "",
                    "type": "abbreviation"
                })

        # Паттерн для "BAROBarometric"
        pattern_joined = r'([A-ZА-Я]{2,})([A-Z][a-z]+[^\s]*)'
        for match in re.finditer(pattern_joined, text, re.IGNORECASE):
            term = match.group(1).strip()
            definition = match.group(2).strip()
            if 2 <= len(term) <= 15 and len(definition) > 3:
                candidates.append({
                    "term": term,
                    "definition": definition,
                    "context": "",
                    "type": "abbreviation"
                })
        print(f"🔍 Отобрано {len(candidates)} кандидатов (из них {len(abbrev_candidates)} аббревиатур)")
        return candidates

    # ---------- Вспомогательные методы ----------

    def _extract_candidates(self, text: str, lang: str) -> List[Dict]:
        """
        Комбинирует NLP (spaCy) и regex для извлечения кандидатов.
        Приоритет — аббревиатуры.
        """
        candidates = []

        # 1. Извлекаем аббревиатуры (приоритет)
        if HAS_SPACY:
            candidates.extend(self._extract_candidates_nlp(text, lang))
        regex_candidates = self._extract_candidates_regex(text, lang)  # <-- теперь есть
        candidates.extend(regex_candidates)

        # 2. Дедупликация
        seen = {}
        unique = []
        for c in candidates:
            term = c.get("term", "").strip().lower()
            if term and term not in seen:
                seen[term] = True
                unique.append(c)
        candidates = unique

        # 3. Сортируем: сначала аббревиатуры (чем короче, тем лучше), затем остальные
        candidates.sort(key=lambda x: (
            0 if x.get("type") == "abbreviation" else 1,
            len(x["term"])
        ))

        # 4. Ограничиваем: берём топ-50 только из аббревиатур
        abbrev_candidates = [c for c in candidates if c.get("type") == "abbreviation"]
        other_candidates = [c for c in candidates if c.get("type") != "abbreviation"]

        if len(abbrev_candidates) < 30:
            candidates = abbrev_candidates + other_candidates[:50 - len(abbrev_candidates)]
        else:
            candidates = abbrev_candidates[:50]

        print(f"🔍 Отобрано {len(candidates)} кандидатов (из них {len(abbrev_candidates)} аббревиатур)")
        return candidates

    def _extract_candidates_regex(self, text: str, lang: str) -> List[Dict]:
        """
        Извлекает кандидаты с помощью регулярных выражений.
        """
        candidates = []

        # 1. Пар "термин — определение"
        patterns = [
            r'([А-Яа-яA-Za-z\s\-\./]{2,50})\s*[—\-:]\s*([^.\n]{5,300})',
            r'([А-Яа-яA-Za-z\s\-\./]{2,50})\s*=\s*([^.\n]{5,300})',
        ]
        for pattern in patterns:
            matches = re.findall(pattern, text)
            for term, definition in matches:
                term_clean = term.strip()
                def_clean = definition.strip()
                if 2 < len(term_clean) < 50 and 5 < len(def_clean) < 300:
                    candidates.append({
                        "term": term_clean,
                        "definition": def_clean,
                        "context": "",
                        "type": "regex_pair"
                    })

        # 2. Аббревиатуры (дополнительные форматы, которые не покрыты табличным методом)
        abbrev_patterns = [
            r'\(([A-ZА-Я]{2,})\)',
            r'([A-ZА-Я]{2,})\s*\(([^)]+)\)',
            r'([A-ZА-Я]{2,})\s*[-—]\s*([^.\n]+)',
        ]
        for pattern in abbrev_patterns:
            matches = re.findall(pattern, text, re.IGNORECASE)
            for match in matches:
                if isinstance(match, tuple) and len(match) == 2:
                    term, definition = match
                else:
                    term = match
                    definition = self._find_abbrev_definition(term, text)
                    if not definition:
                        continue
                term = term.strip()
                definition = definition.strip()
                if 2 <= len(term) <= 15 and len(definition) > 3:
                    candidates.append({
                        "term": term,
                        "definition": definition,
                        "context": "",
                        "type": "abbreviation"
                    })

        return candidates

    def _is_valid_term(self, term: str, lang: str) -> bool:
        """Проверяет, является ли кандидат потенциально полезным термином."""
        if len(term) < self.min_term_len or len(term) > self.max_term_len:
            return False
        if not any(c.isalpha() for c in term):
            return False
        # Проверка на стоп-фразы
        stop_words = self.stop_phrases_ru if lang == 'ru' else self.stop_phrases_en
        words = term.split()
        if all(w.lower() in stop_words for w in words):
            return False
        return True

    def _is_stop_phrase(self, phrase: str, lang: str) -> bool:
        """Проверяет, является ли фраза служебной."""
        stop_words = self.stop_phrases_ru if lang == 'ru' else self.stop_phrases_en
        return phrase.lower() in stop_words

    def _extract_definition_from_context(self, term: str, context: str, lang: str) -> str:
        """Извлекает определение из контекста (если есть)."""
        patterns = [
            r'{}\s*[-—:]\s*([^.\n]+)'.format(re.escape(term)),
            r'{}\s*\(([^)]+)\)'.format(re.escape(term)),
            r'{}\s*=\s*([^.\n]+)'.format(re.escape(term)),
        ]
        for pattern in patterns:
            match = re.search(pattern, context, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        return ""

    def _find_abbrev_definition(self, abbrev: str, text: str) -> str:
        """Ищет расшифровку аббревиатуры в тексте."""
        patterns = [
            r'{}\s*\(([^)]+)\)'.format(re.escape(abbrev)),
            r'{}\s*[-—]\s*([^.\n]+)'.format(re.escape(abbrev)),
            r'{}\s*=\s*([^.\n]+)'.format(re.escape(abbrev)),
            r'{}\s*([A-Za-zА-Яа-я][^\s]+)'.format(re.escape(abbrev)),  # без разделителя
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        return ""

    def _extract_term_from_definition_sentence(self, sent, lang: str) -> Tuple[str, str]:
        """Извлекает термин и определение из предложения с маркером."""
        sent_text = sent.text
        patterns_ru = [
            r'([А-Яа-яA-Za-z\s\-/]{2,30})\s*[-—]\s*это\s+([^.\n]+)',
            r'([А-Яа-яA-Za-z\s\-/]{2,30})\s*называется\s+([^.\n]+)',
        ]
        patterns_en = [
            r'([A-Za-z\s\-/]{2,30})\s*is\s+([^.\n]+)',
            r'([A-Za-z\s\-/]{2,30})\s*means\s+([^.\n]+)',
            r'([A-Za-z\s\-/]{2,30})\s*refers to\s+([^.\n]+)',
        ]
        patterns = patterns_ru if lang == 'ru' else patterns_en
        for pattern in patterns:
            match = re.search(pattern, sent_text, re.IGNORECASE)
            if match:
                term = match.group(1).strip()
                definition = match.group(2).strip()
                if term and definition and len(term) > 1 and len(definition) > 5:
                    return term, definition
        return "", ""

    # ============================================================
    # Шаг 2: LLM-уточнение
    # ============================================================

    def _refine_with_llm(self, candidates: List[Dict], full_text: str, lang: str) -> Dict[str, str]:
        """
        Отправляет кандидатов в LLM для уточнения и генерации кратких определений.
        """
        if not candidates or not self.lm_client:
            return self._filter_candidates(candidates)

        # Формируем список терминов (до 30)
        terms_list = [c["term"] for c in candidates[:30]]
        terms_str = "\n".join([f"- {term}" for term in terms_list])

        # Определяем язык для промпта
        if lang == 'ru':
            instruction = (
                "Ты — ассистент по извлечению терминов из авиационной документации. "
                "Перед тобой список кандидатов в термины. "
                "Отбери только те, которые являются техническими терминами (аббревиатура, название системы, процедуры). "
                "Для каждого отобранного термина дай краткое определение (не более 20 слов). "
                "Если не уверен — всё равно включи термин с минимальным определением. "
                "Игнорируй номера страниц, даты, имена собственные. "
                "Верни ответ в формате JSON: {\"термин\": \"определение\", ...}. "
                "Пример: {\"FCOM\": \"Flight Crew Operations Manual\", \"APU\": \"Auxiliary Power Unit\"}."
            )
        else:
            instruction = (
                "You are an assistant for extracting terms from aviation documentation. "
                "You are given a list of candidate terms. "
                "Select only those that are technical terms (abbreviation, system name, procedure). "
                "For each selected term, provide a brief definition (no more than 20 words). "
                "If not sure, still include the term with a minimal definition. "
                "Ignore page numbers, dates, proper names. "
                "Return the response in JSON format: {\"term1\": \"definition1\", ...}. "
                "Example: {\"FCOM\": \"Flight Crew Operations Manual\", \"APU\": \"Auxiliary Power Unit\"}."
            )

        prompt = f"""
    {instruction}

    Кандидаты в термины:
    {terms_str}

    Ответ (только JSON):
    """

        try:
            response = self.lm_client.chat_complete(
                messages=[
                    {"role": "system", "content": "Ты — ассистент по извлечению терминов. Отвечай только JSON."},
                    {"role": "user", "content": prompt}
                ],
                model=getattr(settings, 'GLOSSARY_REFINE_MODEL', settings.SPELL_CHECK_MODEL),
                temperature=0.1,
                max_tokens=3000,
                context_length=16384,  # увеличил для безопасности
                reload_if_context_mismatch=False,
            )
            print(f"💬 Ответ LLM: {response[:300]}...")

            # Пытаемся распарсить JSON
            try:
                glossary = json.loads(response.strip())
            except json.JSONDecodeError:
                # Если не получилось, ищем JSON через regex
                json_match = re.search(r'\{.*\}', response, re.DOTALL)
                if json_match:
                    glossary = json.loads(json_match.group())
                else:
                    print("⚠️ Не удалось извлечь JSON из ответа LLM")
                    return self._filter_candidates(candidates)

            # Очищаем
            cleaned = {}
            for term, definition in glossary.items():
                term_clean = term.strip()
                def_clean = definition.strip()
                if term_clean and def_clean and len(def_clean) > 2:
                    cleaned[term_clean] = def_clean[:200]

            print(f"🧠 LLM вернула {len(cleaned)} терминов")
            return cleaned
        except Exception as e:
            print(f"⚠️ Ошибка при уточнении глоссария через LLM: {e}")
            return self._filter_candidates(candidates)

    # ============================================================
    # Шаг 3: Пост-обработка
    # ============================================================

    def _filter_candidates(self, candidates: List[Dict]) -> Dict[str, str]:
        """Простая фильтрация кандидатов без LLM."""
        glossary = {}
        seen_terms = set()
        for c in candidates:
            term = c.get("term", "").strip()
            definition = c.get("definition", "").strip()
            if not term:
                continue
            if len(term) < self.min_term_len or len(term) > self.max_term_len:
                continue
            if definition and (len(definition) < self.min_def_len or len(definition) > self.max_def_len):
                continue
            # Определяем язык для стоп-слов
            lang = detect_language(term)
            if self._is_stop_phrase(term, lang):
                continue
            term_lower = term.lower()
            if term_lower not in seen_terms:
                seen_terms.add(term_lower)
                if not definition and c.get("context"):
                    definition = self._extract_definition_from_context(term, c["context"], lang)
                if definition:
                    glossary[term] = definition
        return glossary

    def _post_process(self, glossary: Dict[str, str]) -> Dict[str, str]:
        """
        Пост-обработка: удаление шума, обрезка, нормализация.
        """
        if not glossary:
            return {}

        cleaned = {}
        for term, definition in glossary.items():
            term_clean = term.strip()
            def_clean = definition.strip()

            # Удаляем номера страниц, даты, ссылки
            term_clean = re.sub(r'\b(?:Page|p\.|стр\.|с\.|рис\.|Table|Fig\.)\s*\d+\b', '', term_clean, flags=re.IGNORECASE)
            def_clean = re.sub(r'\b(?:Page|p\.|стр\.|с\.|рис\.|Table|Fig\.)\s*\d+\b', '', def_clean, flags=re.IGNORECASE)
            term_clean = re.sub(r'\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}\b', '', term_clean)
            def_clean = re.sub(r'\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}\b', '', def_clean)

            # Удаляем лишние пробелы
            term_clean = re.sub(r'\s+', ' ', term_clean).strip()
            def_clean = re.sub(r'\s+', ' ', def_clean).strip()

            # Обрезаем длинные определения до первого предложения
            if len(def_clean) > self.max_def_len:
                first_sent = re.split(r'[.!?]', def_clean)[0] + '.'
                if len(first_sent) > 10:
                    def_clean = first_sent

            if term_clean and def_clean and len(term_clean) >= self.min_term_len:
                cleaned[term_clean] = def_clean

        return cleaned