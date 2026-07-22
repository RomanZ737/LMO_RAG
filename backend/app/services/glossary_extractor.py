import re
import json
from typing import Dict, Optional, Any
from app.clients.lmstudio_sdk_client import LMStudioSDKClient
from app.core.config import settings
from app.core.lang_utils import detect_language


class GlossaryExtractor:
    def __init__(self):
        self.lm_client = LMStudioSDKClient()
        self.use_llm = getattr(settings, 'ENABLE_GLOSSARY_LLM', True)

    def extract_from_text(self, text: str) -> Dict[str, Any]:
        """
        Извлекает глоссарий из текста.
        Возвращает словарь: {'glossary': {термин: определение}, 'language': 'ru'|'en'}
        """
        # Определяем язык всего текста
        lang = detect_language(text) if text else 'en'

        # 1. Быстрый regex-метод
        glossary = self._extract_with_regex(text)
        if glossary and len(glossary) > 3:
            return {'glossary': glossary, 'language': lang}

        # 2. Если мало или нет терминов – используем LLM
        if self.use_llm:
            glossary = self._extract_with_llm(text, lang)
            return {'glossary': glossary, 'language': lang}

        return {'glossary': {}, 'language': lang}

    def _extract_with_regex(self, text: str) -> Dict[str, str]:
        """
        Ищет шаблоны вида "термин — определение" или "термин - определение".
        """
        pattern = r'([А-Яа-яA-Za-z\s\-\.]+)\s*[—\-]\s*([^.\n]+)'
        matches = re.findall(pattern, text)
        glossary = {}
        for term, definition in matches:
            term_clean = term.strip()
            if 2 < len(term_clean) < 100 and 5 < len(definition) < 500:
                glossary[term_clean] = definition.strip()
        return glossary

    def _extract_with_llm(self, text: str, lang: str) -> Dict[str, str]:
        """
        Использует LLM для извлечения глоссария, если простой метод не дал результатов.
        """
        if len(text) < 200:
            return {}

        # Промпт на языке текста для лучшего извлечения
        if lang == 'ru':
            instruction = (
                "Извлеки из следующего текста все термины (специализированные слова или словосочетания) и их определения. "
                "Термины часто выделены жирным шрифтом, курсивом, или перечислены в списке (например, \"термин — определение\"). "
                "Термины и определения, например, могут находиться в главах или разделах: "
                "\"Определения и сокращения\", \"Abbreviations\", \"ТЕРМИНЫ И ОПРЕДЕЛЕНИЯ\", \"...следующие определения:\", "
                "\"Глоссарий\", \"Список сокращений\", \"Определения\", \"Definitions\", \"List of abbreviations\". "
                "Верни ответ в формате JSON: {\"термин1\": \"определение1\", \"термин2\": \"определение2\", ...}. "
                "Если терминов нет, верни пустой объект {}."
            )
        else:
            instruction = (
                "Extract all terms (specialized words or phrases) and their definitions from the following text. "
                "Terms are often in bold, italics, or listed (e.g., \"term — definition\"). "
                "They may appear in sections like \"Definitions and Abbreviations\", \"Abbreviations\", \"TERMS AND DEFINITIONS\", "
                "\"Glossary\", \"List of abbreviations\", \"Definitions\". "
                "Return a JSON object: {\"term1\": \"definition1\", \"term2\": \"definition2\", ...}. "
                "If no terms, return an empty object {}."
            )

        prompt = f"{instruction}\n\nТекст:\n{text[:10000]}"  # ограничиваем для экономии токенов

        try:
            response = self.lm_client.chat_complete(
                messages=[{"role": "user", "content": prompt}],
                model=settings.METADATA_EXTRACTION_MODEL,
                temperature=0.2,
                max_tokens=2000,
            )
            json_match = re.search(r'\{.*\}', response, re.DOTALL)
            if json_match:
                return json.loads(json_match.group())
        except Exception as e:
            print(f"Ошибка извлечения глоссария через LLM: {e}")
        return {}