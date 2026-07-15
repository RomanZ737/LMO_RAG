from core.models import Documents
from core.models import Documents, DocumentRevisions
from django.db.models import OuterRef, Subquery

def get_documents_by_workspace(workspace_id: int):
    """
    Возвращает список документов для указанного пространства.
    """
    documents = Documents.objects.filter(workspace_id=workspace_id).values('id', 'title')
    return list(documents)


def format_documents_response(documents):
    """
    Форматирует список документов для JSON-ответа (можно использовать как есть).
    """
    return list(documents)



from core.models import Documents, DocumentRevisions
from django.db.models import OuterRef, Subquery

def get_documents_with_latest_revision(workspace_id):
    """
    Возвращает список документов для указанного пространства,
    каждый документ дополнен полями его последней ревизии (по effective_date).
    """
    # Подзапрос для получения ID последней ревизии (по дате вступления, если null – по created_at)
    latest_revision_subquery = DocumentRevisions.objects.filter(
        document_id=OuterRef('id')
    ).order_by('-effective_date', '-created_at').values('id')[:1]

    # Получаем документы с аннотацией полей последней ревизии
    docs = Documents.objects.filter(workspace_id=workspace_id).annotate(
        latest_revision_id=Subquery(latest_revision_subquery)
    )

    # Для каждого документа получаем полные данные последней ревизии (оптимизация)
    doc_ids = [doc.id for doc in docs]
    revision_map = {}
    if doc_ids:
        revisions = DocumentRevisions.objects.filter(
            document_id__in=doc_ids,
            id__in=Subquery(DocumentRevisions.objects.filter(
                document_id=OuterRef('document_id')
            ).order_by('-effective_date', '-created_at').values('id')[:1])
        )
        for rev in revisions:
            revision_map[rev.document_id] = rev

    result = []
    for doc in docs:
        rev = revision_map.get(doc.id)
        result.append({
            'id': doc.id,
            'title': doc.title,
            'document_type': doc.document_type,
            'latest_revision': {
                'id': rev.id if rev else None,
                'label': rev.revision_label if rev else None,
                'effective_date': rev.effective_date.isoformat() if rev and rev.effective_date else None,
            }
        })
    return result