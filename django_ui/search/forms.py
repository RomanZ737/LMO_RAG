from django import forms
from core.models import Workspaces, Documents


class SearchForm(forms.Form):
    query = forms.CharField(
        label='Поисковый запрос',
        max_length=500,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Введите запрос...'
        })
    )
    search_type = forms.ChoiceField(
        label='Тип поиска',
        choices=[
            ('hybrid', 'Гибридный'),
            ('semantic', 'Семантический'),
            ('fulltext', 'Полнотекстовый'),
        ],
        initial='hybrid',
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    top_k = forms.IntegerField(
        label='Количество результатов',
        initial=10,
        min_value=1,
        max_value=100,
        widget=forms.NumberInput(attrs={'class': 'form-control'})
    )
    workspaces = forms.ModelMultipleChoiceField(
        label='Пространства документов',
        queryset=Workspaces.objects.none(),
        required=False,
        widget=forms.SelectMultiple(attrs={
            'class': 'form-select',
            'size': 5,
            'id': 'workspaces-select'
        })
    )
    # Скрытое поле для хранения выбранных документов (ID через запятую)
    documents = forms.CharField(
        required=False,
        widget=forms.HiddenInput(attrs={'id': 'documents-hidden'})
    )
    # Чекбокс агрегации результатов
    aggregate = forms.BooleanField(
        label='Агрегировать результаты',
        required=False,
        initial=False,
        widget=forms.CheckboxInput(attrs={
            'class': 'form-check-input',
            'id': 'aggregate-checkbox',
            'value': '1',  # явное значение для отправки
        })
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Доступные пользователю пространства
        member_workspaces = Workspaces.objects.filter(workspacemembers__user=user)
        owner_workspaces = Workspaces.objects.filter(owner=user)
        available_workspaces = (member_workspaces | owner_workspaces).distinct()
        self.fields['workspaces'].queryset = available_workspaces