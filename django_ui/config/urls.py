from django.contrib import admin
from django.urls import path, include
from django.conf.urls.static import static
from django.conf import settings


urlpatterns = [
    path('admin/', admin.site.urls),
    #path('', include('core.urls', namespace='core')),
    path('', include('search.urls', namespace='search')),
    path('users/', include('users.urls', namespace='users')),
    path('doc_compare/', include('doc_compare.urls', namespace='doc_compare')),
    path('doc_check/', include('doc_check.urls', namespace='doc_check')),
    path('doc_spaces/', include('doc_spaces.urls', namespace='doc_spaces')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)