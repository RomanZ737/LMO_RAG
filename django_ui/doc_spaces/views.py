from django.views.generic import (
    ListView,
    DetailView,
    CreateView,
    UpdateView,
    DeleteView,
    View
)
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.utils.decorators import method_decorator
import requests
import json
from django.db import transaction
from django.db.models import Count, Q
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from core.models import Workspaces, Documents, DocumentRevisions
from .forms import CustomWorkspaceForm, DocumentUploadForm
from django.urls import reverse_lazy
from django.http import JsonResponse
from config import settings
from django.utils import timezone


class DocSpacesListView(LoginRequiredMixin, ListView):
    model = Workspaces
    template_name = 'doc_spaces/doc_spaces_list.html'
    context_object_name = 'doc_spaces'
    paginate_by = 10

    def get_queryset(self):
        qs = Workspaces.objects.filter(
            Q(owner=self.request.user) | Q(members__user=self.request.user)
        ).distinct()
        qs = qs.annotate(doc_count=Count('documents', distinct=True))
        qs = qs.prefetch_related('documents', 'documents__revisions')
        sort = self.request.GET.get('sort', 'date_desc')
        if sort == 'name_asc':
            qs = qs.order_by('name')
        elif sort == 'name_desc':
            qs = qs.order_by('-name')
        elif sort == 'date_asc':
            qs = qs.order_by('updated_at')
        else:
            qs = qs.order_by('-updated_at')
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_sort'] = self.request.GET.get('sort', 'date_desc')
        return context


class DocSpacesDetailView(LoginRequiredMixin, DetailView):
    model = Workspaces
    template_name = 'doc_spaces/doc_spaces_detail.html'


class DocSpacesCreateView(LoginRequiredMixin, CreateView):
    model = Workspaces
    template_name = 'doc_spaces/doc_spaces_create.html'
    form_class = CustomWorkspaceForm
    success_url = reverse_lazy('doc_spaces:list')

    def form_valid(self, form):
        form.instance.owner = self.request.user
        form.instance.created_at = timezone.now()
        form.instance.updated_at = timezone.now()
        return super().form_valid(form)

class DocSpaceUpdateView(LoginRequiredMixin, UserPassesTestMixin, UpdateView):
    model = Workspaces
    form_class = CustomWorkspaceForm
    template_name = 'doc_spaces/doc_space_form.html'
    success_url = reverse_lazy('doc_spaces:list')

    def test_func(self):
        workspace = self.get_object()
        return self.request.user == workspace.owner or self.request.user.is_superuser

    def form_valid(self, form):
        form.instance.updated_at = timezone.now()
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        workspace = self.object
        context['documents'] = workspace.documents.all().prefetch_related('revisions')
        context['upload_form'] = DocumentUploadForm()
        context['document_type_choices'] = Documents._meta.get_field('document_type').choices
        # Добавляем карту для JS
        context['document_type_display_map'] = dict(Documents._meta.get_field('document_type').choices)
        context['FASTAPI_URL'] = settings.FASTAPI_URL
        context['revision_statuses'] = {
            rev.id: rev.processing_status
            for doc in workspace.documents.all()
            for rev in doc.revisions.all()
        }
        return context


@method_decorator(csrf_exempt, name='dispatch')
@method_decorator(require_http_methods(["POST"]), name='dispatch')
class DocumentUpdateView(LoginRequiredMixin, View):
    def post(self, request, document_id):
        try:
            data = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({'error': 'Invalid JSON'}, status=400)

        fields = ['title', 'document_type', 'document_code', 'aircraft_type']
        payload = {k: data.get(k) for k in fields if data.get(k) is not None}
        if not payload:
            return JsonResponse({'error': 'No fields to update'}, status=400)

        fastapi_url = f"{settings.FASTAPI_URL}/documents/{document_id}"
        try:
            response = requests.put(fastapi_url, json=payload, timeout=10)
        except requests.exceptions.RequestException as e:
            return JsonResponse({'error': f'FastAPI connection error: {str(e)}'}, status=500)

        if response.status_code == 200:
            return JsonResponse(response.json())
        else:
            return JsonResponse({'error': response.text}, status=response.status_code)


@method_decorator(csrf_exempt, name='dispatch')
@method_decorator(require_http_methods(["POST"]), name='dispatch')
class RevisionUpdateView(LoginRequiredMixin, View):

    def post(self, request, revision_id):
        try:
            data = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({'error': 'Invalid JSON'}, status=400)

        fields = ['revision_label', 'effective_date', 'revision_number']
        payload = {}
        for field in fields:
            if field in data:
                payload[field] = data[field]

        if not payload:
            return JsonResponse({'error': 'No fields to update'}, status=400)

        try:
            revision = DocumentRevisions.objects.get(id=revision_id)
        except DocumentRevisions.DoesNotExist:
            return JsonResponse({'error': 'Revision not found'}, status=404)

        print(f"📥 Получены данные для ревизии {revision_id}: {payload}")

        if 'revision_label' in payload:
            revision.revision_label = payload['revision_label']
        if 'effective_date' in payload:
            revision.effective_date = payload['effective_date'] or None
        if 'revision_number' in payload:
            revision.revision_number = payload['revision_number']

        revision.save()

        print(f"✅ Обновлена ревизия {revision_id}: номер={revision.revision_number}, метка={revision.revision_label}")
        eff_date = revision.effective_date
        if hasattr(eff_date, 'isoformat'):
            eff_date_str = eff_date.isoformat()
        else:
            eff_date_str = eff_date

        return JsonResponse({
            'revision_label': revision.revision_label,
            'effective_date': eff_date_str,
            'revision_number': revision.revision_number,
        })


@method_decorator(csrf_exempt, name='dispatch')
@method_decorator(require_http_methods(["POST"]), name='dispatch')
class DocumentDeleteView(LoginRequiredMixin, View):
    def post(self, request, revision_id):
        fastapi_url = f"{settings.FASTAPI_URL}/documents/delete/{revision_id}"
        print(f"🚀 DELETE запрос к FastAPI: {fastapi_url}")
        print(f"🚀 Удаление ревизии с ID: {revision_id}")
        try:
            # Увеличиваем таймаут до 60 секунд (было 10)
            response = requests.delete(fastapi_url, timeout=60)
            print(f"✅ Ответ от FastAPI: {response.status_code}")
        except requests.exceptions.RequestException as e:
            return JsonResponse({'error': f'FastAPI connection error: {str(e)}'}, status=500)
        if response.status_code == 200:
            return JsonResponse(response.json())
        else:
            return JsonResponse({'error': response.text}, status=response.status_code)


@method_decorator(csrf_exempt, name='dispatch')
@method_decorator(require_http_methods(["DELETE"]), name='dispatch')
class DocumentBulkDeleteView(LoginRequiredMixin, View):
    def delete(self, request, document_id):
        try:
            doc = Documents.objects.get(id=document_id)
        except Documents.DoesNotExist:
            return JsonResponse({'error': 'Document not found'}, status=404)

        if request.user != doc.workspace.owner and not request.user.is_superuser:
            return JsonResponse({'error': 'Permission denied'}, status=403)

        fastapi_url = f"{settings.FASTAPI_URL}/documents/by-document/{document_id}"
        try:
            resp = requests.delete(fastapi_url, timeout=60)
            if resp.status_code != 200:
                return JsonResponse({'error': resp.text}, status=resp.status_code)
            return JsonResponse(resp.json())
        except requests.exceptions.RequestException as e:
            return JsonResponse({'error': f'FastAPI connection error: {str(e)}'}, status=500)


class DocSpacesDeleteView(LoginRequiredMixin, UserPassesTestMixin, View):
    success_url = reverse_lazy('doc_spaces:list')

    def test_func(self):
        workspace = Workspaces.objects.get(pk=self.kwargs['pk'])
        return self.request.user == workspace.owner or self.request.user.is_superuser

    def post(self, request, pk):
        workspace = Workspaces.objects.get(pk=pk)
        fastapi_url = f"{settings.FASTAPI_URL}/workspaces/{pk}"
        try:
            response = requests.delete(fastapi_url, timeout=60)
            if response.status_code == 200:
                # Если FastAPI успешно удалил, удаляем и запись в Django
                workspace.delete()
                return JsonResponse({'status': 'ok', 'message': 'Workspace deleted'})
            else:
                return JsonResponse({'error': response.text}, status=response.status_code)
        except requests.exceptions.RequestException as e:
            return JsonResponse({'error': f'FastAPI connection error: {str(e)}'}, status=500)


