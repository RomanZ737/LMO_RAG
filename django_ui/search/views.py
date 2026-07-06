import requests
import markdown
from django.shortcuts import render
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import FormView, ListView
from django.contrib import messages
from django.conf import settings
from django.http import JsonResponse

from .forms import SearchForm
from .models import SearchHistory
from .services import get_documents_by_workspace


def api_documents(request):
    workspace_id = request.GET.get('workspace_id')
    if not workspace_id:
        return JsonResponse({'error': 'workspace_id required'}, status=400)
    try:
        workspace_id = int(workspace_id)
    except ValueError:
        return JsonResponse({'error': 'invalid workspace_id'}, status=400)
    documents = get_documents_by_workspace(workspace_id)
    return JsonResponse(documents, safe=False)


class SearchView(LoginRequiredMixin, FormView):
    template_name = 'search/search.html'
    form_class = SearchForm
    login_url = 'users:login'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        query = form.cleaned_data['query']
        search_type = form.cleaned_data['search_type']
        top_k = form.cleaned_data['top_k']
        workspace_ids = [ws.id for ws in form.cleaned_data['workspaces']]
        documents_str = form.cleaned_data.get('documents', '')
        document_ids = []
        if documents_str:
            document_ids = [int(x.strip()) for x in documents_str.split(',') if x.strip()]

        aggregate = form.cleaned_data.get('aggregate', False)

        payload = {
            'query': query,
            'top_k': top_k,
            'search_type': search_type,
        }
        if workspace_ids:
            payload['workspace_ids'] = workspace_ids
        if document_ids:
            payload['document_ids'] = document_ids

        results = []
        raw_response = {}
        aggregated_response_html = None

        try:
            response = requests.post(
                f"{settings.FASTAPI_URL}/search/",
                json=payload,
                timeout=30
            )
            response.raise_for_status()
            raw_response = response.json()
            results = raw_response.get('results', [])
        except requests.exceptions.RequestException as e:
            messages.error(self.request, f'Ошибка при выполнении поиска: {e}')

        # Если агрегация выбрана, сохраняем данные для JS-запроса, но сам запрос не делаем
        aggregate_data = None
        if aggregate and results:
            aggregate_data = {
                'query': query,
                'results': results,
                'workspace_descriptions': [],
                'search_type': search_type,
            }

        # Сохраняем историю (пока без агрегированного ответа)
        history = SearchHistory(
            user=self.request.user,
            query=query,
            search_type=search_type,
            top_k=top_k,
            workspace_ids=workspace_ids,
            document_ids=document_ids,
            raw_response=raw_response,
            formatted_results=results,
            aggregated_response=None,  # пока пусто, заполнится позже через JS
        )
        history.save()

        # Создаём новую форму (сбрасываем чекбокс)
        new_form = SearchForm(user=self.request.user)

        context = self.get_context_data(
            form=new_form,
            results=results,
            query=query,
            FASTAPI_URL=settings.FASTAPI_URL,
            aggregate_was_checked=aggregate,
            aggregate_data=aggregate_data,  # передаём данные для JS
            history_id=history.id,  # чтобы потом обновить запись
        )
        return render(self.request, self.template_name, context)

    def form_invalid(self, form):
        messages.error(self.request, 'Пожалуйста, исправьте ошибки в форме.')
        return super().form_invalid(form)


class HistoryView(LoginRequiredMixin, ListView):
    model = SearchHistory
    template_name = 'search/history.html'
    context_object_name = 'history_list'
    paginate_by = 20

    def get_queryset(self):
        return SearchHistory.objects.filter(user=self.request.user)