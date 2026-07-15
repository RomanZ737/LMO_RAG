from core.models import Workspaces, Documents

def get_workspace_documents(ws_id):
    documents = Documents.objects.filter(workspace__id=ws_id)
    return documents