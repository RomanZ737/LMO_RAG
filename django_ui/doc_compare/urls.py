from django.urls import path
from .views import DocCompareView



app_name = 'doc_compare'

urlpatterns = [
    path('', DocCompareView.as_view(), name='doc_compare'),

]