import requests
import json
from django.shortcuts import render
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import FormView, ListView
from django.contrib import messages
from django.conf import settings
from django.http import JsonResponse
from django.urls import reverse_lazy
from django.views.generic import DeleteView
from django.contrib.auth.mixins import UserPassesTestMixin
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from .services import get_documents_with_latest_revision


import aiohttp
import asyncio
from django.http import HttpResponse
from django.views import View


from .forms import SearchForm
from .models import SearchHistory
from .services import get_documents_by_workspace
from django.views.decorators.csrf import csrf_exempt


def api_documents(request):
    workspace_id = request.GET.get('workspace_id')
    if not workspace_id:
        return JsonResponse({'error': 'workspace_id required'}, status=400)
    try:
        workspace_id = int(workspace_id)
    except ValueError:
        return JsonResponse({'error': 'invalid workspace_id'}, status=400)
    documents = get_documents_with_latest_revision(workspace_id)
    return JsonResponse(documents, safe=False)

#@method_decorator(csrf_exempt, name='dispatch')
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
            aggregated_response=None,
        )
        history.save()

        # Если агрегированный ответ уже есть (например, если мы решим его получать синхронно)
        # Пока оставляем пустым, JS получит его отдельно.
        # Если мы хотим показывать агрегированный ответ сразу, нужно его получить здесь.
        # Но по нашей логике, агрегация выполняется асинхронно через JS.

        # Создаём новую форму (сбрасываем чекбокс)
        new_form = SearchForm(user=self.request.user)

        context = self.get_context_data(
            form=new_form,
            results=results,
            query=query,
            FASTAPI_URL=settings.FASTAPI_URL,
            aggregate_was_checked=aggregate,
            aggregate_data=aggregate_data,
            history_id=history.id,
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
        qs = SearchHistory.objects.filter(user=self.request.user)
        sort = self.request.GET.get('sort', 'date')
        if sort == 'query':
            qs = qs.order_by('query')
        else:
            qs = qs.order_by('-created_at')
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_sort'] = self.request.GET.get('sort', 'date')
        return context


class PDFProxyView(View):
    def get(self, request, revision_id):
        fastapi_url = f"{settings.FASTAPI_URL}/pdf/{revision_id}"
        print(f"🔵 Запрос к FastAPI: {fastapi_url}")
        resp = requests.get(fastapi_url)
        print(f"🔵 Статус FastAPI: {resp.status_code}")
        if resp.status_code != 200:
            print(f"🔵 Ответ FastAPI: {resp.text[:200]}")
            return HttpResponse(f"PDF not found (FastAPI returned {resp.status_code})", status=404)
        response = HttpResponse(resp.content, content_type='application/pdf')
        response['Content-Disposition'] = 'inline; filename="document.pdf"'
        return response

class DeleteHistoryView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self):
        history = get_object_or_404(SearchHistory, pk=self.kwargs['pk'])
        return self.request.user == history.user or self.request.user.is_superuser

    def post(self, request, pk):
        history = get_object_or_404(SearchHistory, pk=pk)
        if not (request.user == history.user or request.user.is_superuser):
            return JsonResponse({'error': 'Permission denied'}, status=403)
        history.delete()
        return JsonResponse({'status': 'ok'})


class SaveAggregatedView(LoginRequiredMixin, View):
    def post(self, request, history_id):
        try:
            data = json.loads(request.body)
            aggregated_response = data.get('aggregated_response', '')
            history = SearchHistory.objects.get(id=history_id, user=request.user)
            history.aggregated_response = aggregated_response
            history.save()
            return JsonResponse({'status': 'ok'})
        except SearchHistory.DoesNotExist:
            return JsonResponse({'error': 'History not found'}, status=404)
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=400)

