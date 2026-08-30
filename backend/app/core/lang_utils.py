"""
Языковые утилиты для мультиязычной поддержки.
Поддерживает русский и английский языки.
"""

import re
from typing import List, Set, Optional, Tuple
from app.core.config import settings
import pymorphy3
from nltk.stem import PorterStemmer
from functools import lru_cache
from app.clients.lmstudio_sdk_client import get_client, LMStudioSDKClient

# =====================================================
# 1. Стоп-слова для русского и английского
# =====================================================

STOP_WORDS_RU = {
    'а', 'без', 'более', 'бы', 'был', 'была', 'были', 'было', 'в', 'вам', 'вас',
    'весь', 'во', 'вот', 'все', 'всего', 'всех', 'вы', 'где', 'да', 'для', 'до',
    'его', 'ее', 'ей', 'ему', 'если', 'есть', 'еще', 'же', 'за', 'из', 'или',
    'им', 'их', 'к', 'как', 'ко', 'когда', 'кто', 'ли', 'либо', 'мне', 'может',
    'мы', 'на', 'над', 'нас', 'не', 'него', 'нее', 'нем', 'них', 'но', 'о',
    'об', 'один', 'она', 'они', 'оно', 'от', 'по', 'под', 'при', 'про', 'с',
    'сам', 'сво', 'себе', 'себя', 'сейчас', 'со', 'так', 'такое', 'там', 'то',
    'того', 'тоже', 'той', 'только', 'том', 'тот', 'ты', 'у', 'уж', 'уже',
    'чего', 'чем', 'что', 'чтобы', 'эта', 'эти', 'это', 'этого', 'этой', 'этом',
    'этот', 'эту', 'я', 'является', 'года', 'лет', 'числе',
    'какой', 'какая', 'какое', 'какие', 'каких', 'каком', 'какому',
    'можно', 'нужно', 'должен', 'должна', 'должно', 'должны'
}

STOP_WORDS_EN = {
    'a', 'an', 'the', 'at', 'on', 'in', 'of', 'to', 'for', 'with', 'without',
    'by', 'from', 'up', 'down', 'off', 'over', 'under', 'through', 'between',
    'among', 'into', 'during', 'within', 'upon', 'toward', 'than', 'so', 'both',
    'each', 'few', 'more', 'most', 'other', 'some', 'such', 'no', 'nor', 'not',
    'only', 'own', 'same', 'then', 'there', 'when', 'where', 'while', 'why',
    'will', 'would', 'could', 'should', 'might', 'must'
}

# =====================================================
# 2. Определение языка
# =====================================================

# Инициализация лемматизаторов
morph = pymorphy3.MorphAnalyzer()
stemmer_en = PorterStemmer()

@lru_cache(maxsize=10000)
def lemmatize_word(word: str, lang: str) -> str:
    """Лемматизирует (русский) или стеммит (английский) одно слово."""
    if lang == 'ru':
        parsed = morph.parse(word)[0]
        return parsed.normal_form
    else:  # en
        return stemmer_en.stem(word)

def lemmatize_text(text: str, lang: str) -> str:
    """Лемматизирует/стеммит все слова в тексте."""
    if not settings.ENABLE_LEMMATIZATION:
        return text
    words = text.split()
    lemmatized = [lemmatize_word(w, lang) for w in words]
    return ' '.join(lemmatized)


def find_focus_word(words: List[str], lang: str) -> Optional[str]:
    """
    Находит основное существительное в списке слов (после лемматизации).
    Возвращает самое длинное существительное или None.
    """
    if lang == 'ru':
        nouns = []
        for w in words:
            parsed = morph.parse(w)[0]
            if parsed.tag.POS == 'NOUN':
                nouns.append(w)
    else:
        # Для английского: берём слова, не входящие в стоп-лист и длиннее 3 символов
        nouns = [w for w in words if w not in STOP_WORDS_EN and len(w) > 3]
    if not nouns:
        return None
    # Берём самое длинное (предполагаем, что оно более специфичное)
    return max(nouns, key=len)


def detect_language(text: str) -> str:
    """
    Определяет язык текста по доле кириллицы.
    Возвращает 'ru' или 'en'.
    """
    if not text:
        return 'en'  # по умолчанию английский

    # Считаем количество русских букв
    cyrillic = sum(1 for ch in text if 'а' <= ch.lower() <= 'я' or ch == 'ё')
    # Считаем общее количество букв (латиница + кириллица)
    total = sum(1 for ch in text if ch.isalpha())
    if total == 0:
        return 'en'

    ratio = cyrillic / total
    # Если более 40% кириллицы — считаем русским
    return 'ru' if ratio > 0.4 else 'en'


# =====================================================
# 3. Извлечение ключевых слов
# =====================================================

def get_stop_words(lang: str) -> Set[str]:
    """Возвращает множество стоп-слов для языка."""
    if lang == 'ru':
        return STOP_WORDS_RU
    else:
        return STOP_WORDS_EN


def is_abbreviation(word: str) -> bool:
    """Проверяет, является ли слово аббревиатурой (все буквы заглавные и длина > 1)."""
    return word.isupper() and len(word) > 1


def extract_keywords(text: str, lang: Optional[str] = None) -> List[str]:
    if lang is None:
        lang = detect_language(text)
    stop = get_stop_words(lang)
    # Извлекаем слова (только буквенные)
    words = re.findall(r'[a-zA-Zа-яА-ЯёЁ]{2,}', text.lower())
    keywords = []
    for w in words:
        # Пропускаем стоп-слова и слишком короткие
        if w in stop or len(w) < 3:
            continue
        # Проверяем, не аббревиатура ли (пропускаем лемматизацию)
        if is_abbreviation(w):
            keywords.append(w)
            continue
        if lang == 'ru':
            parsed = morph.parse(w)[0]
            # Оставляем только существительные, прилагательные, глаголы (инфинитивы)
            if parsed.tag.POS not in ('NOUN', 'ADJF', 'ADJS', 'VERB', 'INFN'):
                continue
            if settings.ENABLE_LEMMATIZATION:
                w = parsed.normal_form
        else:
            if settings.ENABLE_LEMMATIZATION:
                w = stemmer_en.stem(w)
        keywords.append(w)
    return list(set(keywords))


def is_chunk_relevant(chunk_text: str, keywords: List[str], threshold: float = 0.67) -> bool:
    """
    Проверяет, содержит ли чанк пороговое количество ключевых слов.
    Если ключевых слов 1-2, требует наличия всех.
    Если больше, требует хотя бы threshold * total (но не менее 2).
    """
    if not keywords:
        return True

    text_lower = chunk_text.lower()
    found = sum(1 for kw in keywords if kw in text_lower)
    total = len(keywords)

    if total <= 2:
        return found == total
    else:
        required = max(2, int(total * threshold))
        return found >= required


# =====================================================
# 4. Проверка наличия чисел/кодов в запросе
# =====================================================

def contains_numbers_or_codes(text: str) -> bool:
    """
    Проверяет, содержит ли запрос числа или типичные авиационные коды.
    Одиночные буквы (A, B, C) не считаются кодами.
    """
    # Ищем числа (целые или с точкой/дефисом)
    if re.search(r'\b\d+[\d\.\-]*\d*\b', text):
        return True
    # Ищем типичные авиационные коды (заглавные буквы+цифры, минимум 2 буквы, например, FCOM, ETOPS, V1)
    if re.search(r'\b[A-Z]{2,}[\d\-]*[A-Z]*\b', text):
        return True
    # Также проверяем комбинации букв и цифр, например, "B737", "A321"
    if re.search(r'\b[A-Z]\d{2,}\b', text):
        return True
    return False


# =====================================================
# 5. Перевод запроса через LLM
# =====================================================

from app.clients.lmstudio_sdk_client import get_client, LMStudioSDKClient

def translate_query(query: str, target_lang: str, client: Optional[LMStudioSDKClient] = None) -> str:
    source_lang = detect_language(query)
    if source_lang == target_lang:
        return query

    if contains_numbers_or_codes(query):
        return query

    if client is None:
        client = get_client()

    if target_lang == 'ru':
        instruction = "Переведи следующий авиационный запрос с английского на русский. Сохрани все числовые значения, коды и специальные термины без изменений. Верни только перевод, без дополнительных комментариев."
    else:
        instruction = "Translate the following aviation query from Russian to English. Keep all numbers, codes, and special terms unchanged. Return only the translation, no extra comments."

    prompt = f"{instruction}\n\n{query}"

    try:
        # Используем лёгкую модель для перевода (как и для исправления опечаток)
        response = client.chat_complete(
            messages=[
                {"role": "system", "content": "Ты — точный технический переводчик авиационных текстов."},
                {"role": "user", "content": prompt}
            ],
            model=settings.SPELL_CHECK_MODEL,   # вместо TRANSLATION_MODEL
            temperature=settings.TRANSLATION_TEMPERATURE,
            max_tokens=settings.TRANSLATION_MAX_TOKENS,
            context_length=settings.SPELL_CHECK_CONTEXT_LENGTH,  # 1024
            reload_if_context_mismatch=False    # используем сессионную модель
        )
        translated = response.strip().strip('"').strip()
        if not translated or translated.lower() == query.lower():
            print(f"⚠️ Перевод не изменился, возвращаем исходный запрос")
            return query
        print(f"🔄 Перевод запроса с {source_lang} на {target_lang}: '{query}' -> '{translated}'")
        return translated
    except Exception as e:
        print(f"⚠️ Ошибка перевода запроса: {e}")
        return query


# =====================================================
# 6. Определение, нужен ли перевод для полнотекстового поиска
# =====================================================

def should_use_simple_config(query: str) -> bool:
    """
    Возвращает True, если для полнотекстового поиска лучше использовать
    конфиг 'simple' (без учёта языка), например, для запросов с числами/кодами.
    """
    return contains_numbers_or_codes(query)


def contains_cyrillic(text: str) -> bool:
    """Проверяет, есть ли в тексте хотя бы одна кириллическая буква."""
    return any('а' <= ch.lower() <= 'я' or ch == 'ё' for ch in text)

def get_fulltext_config(query: str, chunk_lang: str) -> Tuple[str, str]:
    if chunk_lang == 'ru':
        # Для русских чанков используем исходный запрос (он на русском)
        return 'russian', query
    else:  # chunk_lang == 'en'
        if contains_cyrillic(query):
            # Если есть кириллица – переводим
            translated = translate_query(query, 'en')
            return 'english', translated
        else:
            # Если кириллицы нет – запрос уже на английском
            # Проверяем, есть ли числа/коды для использования simple
            if contains_numbers_or_codes(query):
                return 'simple', query
            else:
                return 'english', query



def get_focus_from_keywords(keywords: List[str], lang: str, original_query: Optional[str] = None) -> Optional[str]:
    """
    Из списка ключевых слов выбирает фокусное слово (основную сущность).
    Приоритет:
    1. Слово, полностью совпадающее с лемматизированным запросом.
    2. Слово, являющееся подстрокой лемматизированного запроса (для составных).
    3. Первое ключевое слово (предполагая порядок значимости от LLM).
    4. Самое длинное слово (fallback).
    """
    if not keywords:
        return None

    # Лемматизируем запрос, если передан
    lemmatized_query = None
    if original_query:
        lemmatized_query = lemmatize_text(original_query, lang)

    # 1. Точное совпадение с запросом
    if lemmatized_query:
        for kw in keywords:
            if kw == lemmatized_query:
                return kw

    # 2. Подстрока запроса (для составных терминов)
    if lemmatized_query:
        for kw in keywords:
            if kw in lemmatized_query:
                return kw

    # 3. Ищем составной термин (содержит дефис или пробел)
    compound = None
    for w in keywords:
        if '-' in w or (lang == 'en' and ' ' in w):
            compound = w
            break
    if compound:
        return compound

    # 4. Возвращаем первое слово
    return keywords[0]