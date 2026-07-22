from django.db import models
from django.conf import settings
from app.db.enums.workspace_type import WorkspaceType
from app.db.enums.document_type import DocumentType
from app.db.enums.workspace_role import WorkspaceRole



# Создаём списки choices с русскими названиями
WORKSPACE_TYPE_CHOICES = [
    (WorkspaceType.AVIATION.value, 'Авиация'),
    (WorkspaceType.LEGAL.value, 'Юридический'),
    (WorkspaceType.TECHNICAL.value, 'Технический'),
    (WorkspaceType.CUSTOM.value, 'Пользовательский'),
]

DOCUMENT_TYPE_CHOICES = [
    (DocumentType.FCOM.value, "FCOM"),
    (DocumentType.FCTM.value, "FCTM"),
    (DocumentType.QRH.value, "QRH"),
    (DocumentType.OM.value, "РПП"),
    (DocumentType.MEL.value, "MEL"),
    (DocumentType.NEF.value, "NEF"),
    (DocumentType.CDL.value, "CDL"),
    (DocumentType.REGULATION.value, "Руководящие"),
    (DocumentType.TECHNICAL.value, "Технические"),
    (DocumentType.CUSTOM.value, "Пользовательские")
]

WORKSPACE_ROLE_CHOICES = [
    (WorkspaceRole.OWNER.value, "Владелец"),
    (WorkspaceRole.EDITOR.value, "Редактор"),
    (WorkspaceRole.VIEWER.value, "Пользователь"),
]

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


from django.db import models
import json

class SafeJSONField(models.JSONField):
    def from_db_value(self, value, expression, connection):
        if value is None:
            return None
        if isinstance(value, dict):
            return value
        try:
            return json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return value

class DocumentRevisions(models.Model):
    document = models.ForeignKey('Documents', models.DO_NOTHING, related_name='revisions')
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
    processing_status = models.CharField(max_length=20, default='PENDING')
    glossary = SafeJSONField(blank=True, null=True)
    glossary_language = models.CharField(max_length=10, blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'document_revisions'


class Documents(models.Model):
    workspace = models.ForeignKey('Workspaces', models.DO_NOTHING, related_name='documents')
    title = models.CharField(max_length=500)
    document_type = models.TextField(choices=DOCUMENT_TYPE_CHOICES, default=DocumentType.CUSTOM.value)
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
    workspace = models.ForeignKey('Workspaces', models.DO_NOTHING, related_name='members')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.DO_NOTHING)
    role = models.TextField(choices=WORKSPACE_ROLE_CHOICES, default=WorkspaceRole.OWNER.value)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'workspace_members'


class Workspaces(models.Model):
    name = models.CharField(max_length=255)
    description = models.CharField(max_length=2000, blank=True, null=True)
    workspace_type = models.TextField(choices=WORKSPACE_TYPE_CHOICES, default=WorkspaceType.CUSTOM.value)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.DO_NOTHING)
    is_public = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'workspaces'