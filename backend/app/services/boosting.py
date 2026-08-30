"""
Бустинг точных совпадений.
"""

from typing import List, Dict


def boost_exact_matches(
    items: List[dict],
    query: str,
    lang: str,
    keywords_by_lang: Dict[str, List[str]],
    phrases_by_lang: Dict[str, List[str]]
) -> List[dict]:
    for item in items:
        chunk_lang = item.get("metadata", {}).get("language", "en")
        keywords = keywords_by_lang.get(chunk_lang, [])
        phrases = phrases_by_lang.get(chunk_lang, [])
        text = item.get("text", "").lower()
        boost = 0.0
        for phrase in phrases:
            if phrase in text:
                boost += 0.1
        if keywords:
            all_present = all(kw in text for kw in keywords)
            if all_present:
                boost += 0.5
        if boost > 0:
            item["score"] = item["score"] * (1 + boost)
            item["score"] = min(item["score"], 1.0)
    return items