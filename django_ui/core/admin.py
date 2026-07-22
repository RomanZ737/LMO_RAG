from django.contrib import admin
from core.models import Chunks, DocumentRevisions, DocumentRevisions


@admin.register(Chunks)
class ChunksAdmin(admin.ModelAdmin):
    list_display = ('document', 'updated_at', 'text', 'page_start', 'page_end')
    list_filter = ('revision', 'text')
    search_fields = ('revision', 'document', 'text',)

@admin.register(DocumentRevisions)
class DocumentRevisionsAdmin(admin.ModelAdmin):
    list_display = (id, 'document', 'revision_number', 'file_name', 'glossary')
    list_filter = ('document', 'file_name')
    search_fields = ('document', 'file_name')




