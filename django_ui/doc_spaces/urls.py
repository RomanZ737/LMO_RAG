from django.urls import path
from .views import DocSpacesListView



app_name = 'doc_spaces'

urlpatterns = [
    path('doc_spaces/list', DocSpacesListView.as_view(), name='doc_spaces'),

]