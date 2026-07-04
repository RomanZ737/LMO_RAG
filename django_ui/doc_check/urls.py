from django.urls import path
from .views import DocCheckView



app_name = 'doc_check'

urlpatterns = [
    path('', DocCheckView.as_view(), name='doc_check'),

]