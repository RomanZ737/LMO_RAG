"""
Расширение запроса через глоссарий.
"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import settings
from app.db.models import DocumentRevision, Document
from app.core.lang_utils import detect_language, extract_keywords, translate_query


async def expand_query_with_glossary(
    query: str,
    db: AsyncSession,
    workspace_ids: list,
    document_ids: list,
    lm_client
) -> str:
    if not settings.ENABLE_QUERY_EXPANSION:
        return query

    query_lang = detect_language(query)
    stmt = select(DocumentRevision).join(Document)
    conditions = []
    if workspace_ids:
        conditions.append(Document.workspace_id.in_(workspace_ids))
    if document_ids:
        conditions.append(Document.id.in_(document_ids))
    if conditions:
        stmt = stmt.where(*conditions)

    result = await db.execute(stmt)
    revisions = result.scalars().all()

    glossaries = {}
    for rev in revisions:
        if rev.glossary and isinstance(rev.glossary, dict):
            lang = getattr(rev, 'glossary_language', None) or 'en'
            glossaries.setdefault(lang, {}).update(rev.glossary)

    if not glossaries:
        return query

    keywords = extract_keywords(query, query_lang)
    expansions = []
    for glang, glossary in glossaries.items():
        search_kw = keywords
        if glang != query_lang:
            translated = translate_query(query, glang, client=lm_client)
            search_kw = extract_keywords(translated, glang)
        for kw in search_kw:
            for term, definition in glossary.items():
                if kw in term.lower() or term.lower() in kw:
                    expansions.append(definition)
                    break
    if expansions:
        unique = list(set(expansions))[:5]
        return query + " " + " ".join(unique)
    return query