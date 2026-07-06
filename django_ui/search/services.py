from core.models import Documents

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