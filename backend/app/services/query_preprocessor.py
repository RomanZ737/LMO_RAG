"""
Сервис предобработки поискового запроса.
Использует pymorphy2 для лемматизации (выделение нормальных форм слов) и извлечения ключевых слов.
"""

import re
import pymorphy2
from typing import List, Set, Dict, Optional
from app.core.config import settings

# Стоп-слова (можно расширять)
STOP_WORDS = {
    'это', 'как', 'так', 'и', 'в', 'во', 'на', 'с', 'со', 'к', 'у', 'по',
    'о', 'об', 'от', 'до', 'за', 'из', 'под', 'над', 'при', 'без', 'для',
    'между', 'через', 'вдоль', 'вокруг', 'около', 'перед', 'после',
    'кроме', 'вместо', 'вследствие', 'несмотря', 'благодаря', 'согласно',
    'вопреки', 'напротив', 'навстречу', 'относительно', 'внутри', 'снаружи',
    'что', 'чтобы', 'потому', 'поэтому', 'затем', 'однако', 'если', 'как',
    'также', 'тоже', 'ещё', 'уже', 'весь', 'вся', 'всё', 'все', 'сам', 'сама',
    'само', 'сами', 'такой', 'такая', 'такое', 'такие', 'также', 'тоже',
    'очень', 'слишком', 'весьма', 'почти', 'совсем', 'чуть', 'едва', 'лишь',
    'только', 'этот', 'эта', 'это', 'эти', 'тот', 'та', 'то', 'те',
}

# Разрешенные части речи для ключевых слов
ALLOWED_POS = {'NOUN', 'ADJF', 'ADJS', 'VERB', 'INFN'}  # существительные, прилагательные, глаголы


class QueryPreprocessor:
    def __init__(self):
        self.morph = pymorphy2.MorphAnalyzer()
        self.stop_words = STOP_WORDS

    def preprocess(self, query: str) -> Dict[str, any]:
        """
        Основной метод: принимает запрос, возвращает обработанные данные.
        """
        if not query or not query.strip():
            return {
                'original': query,
                'lemmatized': query,
                'keywords': [],
                'terms': [],
                'normalized': query,
            }

        # 1. Очистка и токенизация
        tokens = self._tokenize(query)

        # 2. Лемматизация
        lemmas = self._lemmatize_tokens(tokens)

        # 3. Удаление стоп-слов
        filtered = self._remove_stopwords(lemmas)

        # 4. Извлечение ключевых слов (только значимые части речи)
        keywords = self._extract_keywords(tokens, lemmas)

        # 5. Нормализованный запрос (из лемм, для полнотекстового поиска)
        normalized_query = ' '.join(lemmas)

        # 6. Собранные термины для поиска в глоссарии (леммы + оригинальные слова)
        terms = list(set(lemmas + [t for t, _ in tokens]))

        return {
            'original': query,
            'lemmatized': ' '.join(lemmas),
            'keywords': keywords,
            'terms': terms,
            'normalized': normalized_query,
            'tokens': tokens,
            'lemmas': lemmas,
        }

    def _tokenize(self, text: str) -> List[tuple]:
        """Разбивает текст на слова и приводит к нижнему регистру."""
        # Удаляем пунктуацию и разбиваем по пробелам
        words = re.findall(r'[а-яa-zё]+', text.lower(), re.IGNORECASE)
        return [(w, w) for w in words]

    def _lemmatize_tokens(self, tokens: List[tuple]) -> List[str]:
        """Лемматизирует токены."""
        lemmas = []
        for word, _ in tokens:
            parsed = self.morph.parse(word)
            if parsed:
                lemma = parsed[0].normal_form
                lemmas.append(lemma)
            else:
                lemmas.append(word)
        return lemmas

    def _remove_stopwords(self, lemmas: List[str]) -> List[str]:
        """Удаляет стоп-слова."""
        return [l for l in lemmas if l not in self.stop_words and len(l) > 1]

    def _extract_keywords(self, tokens: List[tuple], lemmas: List[str]) -> List[str]:
        """Извлекает ключевые слова (существительные, прилагательные, глаголы)."""
        keywords = []
        for (word, _), lemma in zip(tokens, lemmas):
            if lemma in self.stop_words or len(lemma) <= 1:
                continue
            parsed = self.morph.parse(word)
            if parsed:
                pos = parsed[0].tag.POS
                if pos in ALLOWED_POS:
                    keywords.append(lemma)
        return list(set(keywords))  # уникальные

    def expand_query_with_keywords(self, query: str, keywords: List[str]) -> str:
        """Расширяет запрос ключевыми словами (усиление значимых терминов)."""
        if not keywords:
            return query
        # Добавляем ключевые слова в конец запроса (можно и в начало, или с разными весами)
        return f"{query} {' '.join(keywords)}"