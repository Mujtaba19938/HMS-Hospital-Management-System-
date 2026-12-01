from decimal import Decimal

from django import forms
from django.forms import formset_factory
from django.utils import timezone

from patients.models import Patient

from .models import InvoiceItem, Payment


class DateInput(forms.DateInput):
    input_type = 'date'


MONEY_FIELD = dict(max_digits=10, decimal_places=2, min_value=Decimal('0'))
MONEY_ERRORS = {'invalid': 'Charge must be a number.', 'max_decimal_places': 'Use at most 2 decimal places.', 'max_digits': 'That amount is too large.'}


class PatientLookupForm(forms.Form):
    patient_id = forms.CharField(label='Patient ID', max_length=10, widget=forms.TextInput(attrs={'autocomplete': 'off', 'placeholder': 'for example P001'}))

    def clean_patient_id(self):
        patient = Patient.objects.filter(patient_id__iexact=self.cleaned_data['patient_id'].strip()).first()
        if patient is None:
            raise forms.ValidationError('Patient not found.')
        self.patient = patient
        return patient.patient_id


class ChargeLineForm(forms.Form):
    """One manual charge line. A line with nothing filled in is ignored."""

    charge_type = forms.ChoiceField(label='Type', required=False, choices=[('', '-')] + [c for c in InvoiceItem.ChargeType.choices])
    description = forms.CharField(label='Description', required=False, max_length=200)
    quantity = forms.IntegerField(label='Quantity', required=False, min_value=1, initial=1, error_messages={'invalid': 'Quantity must be a whole number.'})
    unit_price = forms.DecimalField(label='Unit price (Rs)', required=False, error_messages=MONEY_ERRORS, **MONEY_FIELD)

    def clean(self):
        data = super().clean()
        if not self.has_changed():
            return data
        filled = [data.get('charge_type'), (data.get('description') or '').strip(), data.get('unit_price')]
        if not any(value not in (None, '') for value in filled):
            return data                       # only the default quantity: an empty line
        for name, label in (('charge_type', 'type'), ('description', 'description'), ('unit_price', 'unit price')):
            value = data.get(name)
            if (value in (None, '') or (isinstance(value, str) and not value.strip())) and name not in self.errors:
                self.add_error(name, f'Give the {label} or clear this line.')
        if data.get('quantity') is None and 'quantity' not in self.errors:
            data['quantity'] = 1
        return data

    def line(self):
        """The cleaned line as a dictionary, or None if it was left empty."""
        data = self.cleaned_data
        if not (data.get('charge_type') and (data.get('description') or '').strip() and data.get('unit_price') is not None):
            return None
        return {'charge_type': data['charge_type'], 'description': data['description'].strip(), 'quantity': data.get('quantity') or 1,
                'unit_price': data['unit_price']}


ChargeFormSet = formset_factory(ChargeLineForm, extra=4)


class InvoiceOptionsForm(forms.Form):
    include_auto = forms.BooleanField(label='Include the charges collected automatically', required=False, initial=True)
    discount = forms.DecimalField(label='Discount (Rs)', required=False, initial=Decimal('0'), error_messages={**MONEY_ERRORS, 'invalid': 'Discount must be a number.'},
                                  help_text='Admin only; at most 20% of the subtotal.', **MONEY_FIELD)

    def __init__(self, *args, is_admin=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not is_admin:
            del self.fields['discount']


class PaymentForm(forms.Form):
    amount = forms.DecimalField(label='Amount (Rs)', max_digits=12, decimal_places=2, min_value=Decimal('0.01'),
                                error_messages={'invalid': 'Payment must be a number.', 'min_value': 'Payment must be greater than zero.',
                                                'max_decimal_places': 'Use at most 2 decimal places.'})
    method = forms.ChoiceField(label='Method', choices=[('', 'Choose...')] + list(Payment.Method.choices))
    date = forms.DateField(label='Date', widget=DateInput(format='%Y-%m-%d'),
                           error_messages={'invalid': 'Date must be a real date written YYYY-MM-DD, for example 2030-01-07.'})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['date'].initial = timezone.localdate()
