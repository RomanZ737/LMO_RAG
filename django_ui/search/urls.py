from django.urls import path
from .views import SearchView, HistoryView, api_documents, PDFProxyView, DeleteHistoryView, SaveAggregatedView

app_name = 'search'

urlpatterns = [
    path('', SearchView.as_view(), name='search'),
    path('history/', HistoryView.as_view(), name='history'),
    path('history/delete/<int:pk>/', DeleteHistoryView.as_view(), name='delete_history'),
    path('history/save_aggregated/<int:history_id>/', SaveAggregatedView.as_view(), name='save_aggregated'),
    path('api/documents/', api_documents, name='api_documents'),
    path('pdf-proxy/<int:revision_id>/', PDFProxyView.as_view(), name='pdf_proxy'),
]