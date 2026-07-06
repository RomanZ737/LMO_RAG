from django.urls import path
from .views import SearchView, HistoryView, api_documents

app_name = 'search'

urlpatterns = [
    path('', SearchView.as_view(), name='search'),
    path('history/', HistoryView.as_view(), name='history'),
    path('api/documents/', api_documents, name='api_documents'),
]