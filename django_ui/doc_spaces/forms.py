from django import forms
from core.models import Workspaces, Documents


class CustomWorkspaceForm(forms.ModelForm):
    class Meta:
        model = Workspaces
        fields = ['name', 'description', 'workspace_type', 'is_public']

        widgets = {
            'description': forms.Textarea(attrs={'rows': 3}),
            'is_public': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)  # современный синтаксис (без self повторно)
        # Добавляем класс form-control ко всем полям, кроме чекбокса (у него уже есть)
        for field_name, field in self.fields.items():
            if field_name != 'is_public':
                field.widget.attrs['class'] = 'form-control'

        self.fields['name'].widget.attrs['placeholder'] = 'Название пространства'
        self.fields['description'].widget.attrs['placeholder'] = 'Введите краткое описание'
        self.fields['workspace_type'].label = 'Тип пространства'
        self.fields['name'].label = 'Название'
        self.fields['description'].label = 'Описание'
        self.fields['is_public'].label = 'Публичное'


class DocumentUploadForm(forms.Form):
    document_title = forms.CharField(
        max_length=500,
        label='Название документа',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Введите название'})
    )
    document_type = forms.ChoiceField(
        choices=Documents._meta.get_field('document_type').choices,
        label='Тип документа',
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    document_code = forms.CharField(
        max_length=50,
        label='Код документа',
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Например: i-01-097_2_9'})
    )

    aircraft_type = forms.CharField(
        max_length=10,
        label='Тип ВС',
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Если применимо: B737'})
    )

    revision_number = forms.IntegerField(
        required=False,
        label='Номер издания',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Например: 6'})
    )
    revision_label = forms.CharField(
        max_length=100,
        label='Метка ревизии',
        help_text='Например: rev.1',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'rev.1'})
    )
    effective_date = forms.DateField(
        required=False,
        label='Действует с/до',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'})
    )
    file = forms.FileField(
        label='PDF-файл',
        allow_empty_file=False,
        widget=forms.FileInput(attrs={'class': 'form-control'})
    )

    def clean_file(self):
        file = self.cleaned_data['file']
        if not file.name.endswith('.pdf'):
            raise forms.ValidationError('Допустимы только PDF-файлы.')
        return file