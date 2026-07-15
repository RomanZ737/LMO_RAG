from django.urls import path
from .views import (
    DocSpacesListView,
    DocSpacesCreateView,
    DocSpaceUpdateView,
    DocSpacesDeleteView,
    DocumentUpdateView,
    RevisionUpdateView,
    DocumentDeleteView,
    DocumentBulkDeleteView,
)

app_name = 'doc_spaces'

urlpatterns = [
    path('list/', DocSpacesListView.as_view(), name='list'),
    path('create/', DocSpacesCreateView.as_view(), name='create'),
    path('update/<int:pk>/', DocSpaceUpdateView.as_view(), name='update'),
    path('delete/<int:pk>/', DocSpacesDeleteView.as_view(), name='delete'),
    path('api/document/<int:document_id>/update/', DocumentUpdateView.as_view(), name='document_update'),
    path('api/document/<int:document_id>/delete/', DocumentBulkDeleteView.as_view(), name='document_delete'),
    path('api/revision/<int:revision_id>/update/', RevisionUpdateView.as_view(), name='revision_update'),
    path('api/revision/<int:revision_id>/delete/', DocumentDeleteView.as_view(), name='revision_delete'),
]