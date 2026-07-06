# core/templatetags/markdown_extras.py
from django import template
from django.utils.safestring import mark_safe
import markdown

register = template.Library()

@register.filter(name='markdown')
def render_markdown(text):
    print("🔍 Фильтр markdown вызван, текст:", text[:100])  # отладка
    if not text:
        return ''
    # Преобразуем Markdown в HTML с поддержкой ссылок и экранированием
    html = markdown.markdown(text, extensions=['extra', 'nl2br'])

    print("🔍 HTML после преобразования:", html[:100])
    return mark_safe(html)