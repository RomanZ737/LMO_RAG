"""
Reciprocal Rank Fusion.
"""

from app.core.config import settings


def reciprocal_rank_fusion(
    semantic_results,
    fulltext_results,
    k=60,
    top_k=10,
    text_weight=None,
    vector_weight=None
):
    if text_weight is None:
        text_weight = settings.RRF_TEXT_WEIGHT
    if vector_weight is None:
        vector_weight = settings.RRF_VECTOR_WEIGHT

    scores = {}
    for rank, (item, score) in enumerate(semantic_results, start=1):
        payload = item.get("payload", {})
        uid = f"{payload.get('document_id')}_{payload.get('revision_id')}_{payload.get('chunk_index')}"
        scores.setdefault(uid, 0.0)
        scores[uid] += vector_weight / (k + rank)
        scores[f"data_{uid}"] = {"item": item, "score": score, "source": "semantic"}

    for rank, (item, score) in enumerate(fulltext_results, start=1):
        meta = item.get("metadata", {})
        uid = f"{meta.get('document_id')}_{meta.get('revision_id')}_{meta.get('chunk_index')}"
        scores.setdefault(uid, 0.0)
        scores[uid] += text_weight / (k + rank)
        scores[f"data_{uid}"] = {"item": item, "score": score, "source": "fulltext"}

    sorted_uids = sorted([u for u in scores if not u.startswith("data_")], key=lambda x: scores[x], reverse=True)
    results = []
    for uid in sorted_uids[:top_k]:
        data = scores.get(f"data_{uid}")
        if data:
            item = data["item"]
            if data["source"] == "semantic":
                payload = item.get("payload", {})
                results.append({
                    "text": payload.get("text", ""),
                    "score": scores[uid],
                    "metadata": payload
                })
            else:
                results.append({
                    "text": item.get("text", ""),
                    "score": scores[uid],
                    "metadata": item.get("metadata", {})
                })
    return results