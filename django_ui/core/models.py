from django.db import models
from django.conf import settings


class Chunks(models.Model):
    document = models.ForeignKey('Documents', models.DO_NOTHING)
    revision = models.ForeignKey('DocumentRevisions', models.DO_NOTHING)
    text = models.TextField()
    payload = models.TextField()
    chunk_index = models.IntegerField()
    page_start = models.IntegerField(blank=True, null=True)
    page_end = models.IntegerField(blank=True, null=True)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'chunks'


class DocumentRevisions(models.Model):
    document = models.ForeignKey('Documents', models.DO_NOTHING)
    revision_number = models.IntegerField(blank=True, null=True)
    revision_label = models.CharField(max_length=100)
    effective_date = models.DateField(blank=True, null=True)
    file_name = models.CharField(max_length=500)
    file_path = models.CharField(max_length=2000)
    checksum = models.CharField(max_length=128)
    page_count = models.IntegerField()
    file_size = models.IntegerField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.DO_NOTHING, db_column='created_by')
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'document_revisions'


class Documents(models.Model):
    workspace = models.ForeignKey('Workspaces', models.DO_NOTHING)
    title = models.CharField(max_length=500)
    document_type = models.TextField()
    document_code = models.CharField(max_length=100, blank=True, null=True)
    aircraft_type = models.CharField(max_length=50, blank=True, null=True)
    pdf_title = models.CharField(max_length=1000, blank=True, null=True)
    pdf_keywords = models.CharField(max_length=4000, blank=True, null=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.DO_NOTHING, db_column='created_by')
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'documents'


class WorkspaceMembers(models.Model):
    workspace = models.ForeignKey('Workspaces', models.DO_NOTHING)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.DO_NOTHING)
    role = models.TextField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'workspace_members'


class Workspaces(models.Model):
    name = models.CharField(max_length=255)
    description = models.CharField(max_length=2000, blank=True, null=True)
    workspace_type = models.TextField()
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.DO_NOTHING)
    is_public = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'workspaces'