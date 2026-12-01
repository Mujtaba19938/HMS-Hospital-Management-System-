from django import forms
from django.utils import timezone

from .models import Medicine


class DateInput(forms.DateInput):
    input_type = 'date'


DATE_ERRORS = {'invalid': 'Date must be a real date written YYYY-MM-DD, for example 2030-01-07.'}


class MedicineEditForm(forms.ModelForm):
    """Name, category, price, expiry and supplier. Quantity is deliberately not here: use Add stock or Issue."""

    class Meta:
        model = Medicine
        fields = ['name', 'category', 'price', 'expiry_date', 'supplier']
        labels = {'expiry_date': 'Expiry date', 'supplier': 'Supplier (optional)', 'price': 'Price (Rs)'}
        widgets = {'expiry_date': DateInput(format='%Y-%m-%d'), 'price': forms.NumberInput(attrs={'step': '0.01', 'min': 0})}
        error_messages = {'expiry_date': DATE_ERRORS}

    def _clean_text(self, name, label):
        value = ' '.join(self.cleaned_data[name].split())
        if not value:
            raise forms.ValidationError(f'{label} cannot be blank.')
        return value

    def clean_name(self):
        return self._clean_text('name', 'Medicine name')

    def clean_category(self):
        return self._clean_text('category', 'Category')


class MedicineForm(MedicineEditForm):
    """Adding a medicine also takes the opening stock (which becomes the first stock movement)."""

    quantity = forms.IntegerField(label='Opening stock', min_value=0, initial=0, help_text='Whole units; 0 if none yet.',
                                  error_messages={'invalid': 'Quantity must be a whole number.'})

    class Meta(MedicineEditForm.Meta):
        fields = ['name', 'category', 'price', 'quantity', 'expiry_date', 'supplier']


class QuantityForm(forms.Form):
    quantity = forms.IntegerField(label='Quantity', min_value=1, error_messages={'invalid': 'Quantity must be a whole number.'},
                                  widget=forms.NumberInput(attrs={'min': 1, 'inputmode': 'numeric'}))


class DispenseForm(QuantityForm):
    medicine = forms.ModelChoiceField(label='Medicine from the catalogue', queryset=Medicine.objects.none(), empty_label='Choose...')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['medicine'].queryset = Medicine.objects.filter(expiry_date__gte=timezone.localdate()).order_by('name')
        self.fields['medicine'].label_from_instance = lambda m: f'{m.medicine_id} {m.name} ({m.quantity} in stock)'
        self.order_fields(['medicine', 'quantity'])
