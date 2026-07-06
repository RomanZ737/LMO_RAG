from django.db import models
from django.conf import settings


class SearchHistory(models.Model):
    """
    Модель для хранения истории поисковых запросов пользователя,
    включая сырые и обработанные результаты, а также агрегированный ответ.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='search_history',
        verbose_name='Пользователь'
    )
    query = models.CharField(max_length=500, verbose_name='Поисковый запрос')
    search_type = models.CharField(
        max_length=20,
        choices=[
            ('semantic', 'Семантический'),
            ('fulltext', 'Полнотекстовый'),
            ('hybrid', 'Гибридный'),
        ],
        default='hybrid',
        verbose_name='Тип поиска'
    )
    workspace_ids = models.JSONField(
        default=list,
        blank=True,
        verbose_name='ID пространств'
    )
    document_ids = models.JSONField(
        default=list,
        blank=True,
        verbose_name='ID документов'
    )
    top_k = models.PositiveIntegerField(
        default=10,
        verbose_name='Количество результатов'
    )
    raw_response = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='Сырой ответ от FastAPI'
    )
    formatted_results = models.JSONField(
        default=list,
        blank=True,
        verbose_name='Обработанные результаты для отображения'
    )
    aggregated_response = models.TextField(
        blank=True,
        null=True,
        verbose_name='Агрегированный ответ (HTML)'
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата и время запроса'
    )

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'История поиска'
        verbose_name_plural = 'Истории поиска'

    def __str__(self):
        return f'{self.user.username} – {self.query[:50]}'