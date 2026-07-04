from django.views.generic import ListView
from core.models import Workspaces


class DocSpacesListView(ListView):
    model = Workspaces
    template_name = 'doc_spaces/doc_spaces_list.html'
    context_object_name = 'doc_spaces'