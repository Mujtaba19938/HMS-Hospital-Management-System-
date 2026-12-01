from django import forms
from django.utils import timezone

from doctors.models import Doctor
from patients.models import Patient

from .models import EmergencyCase

PRIORITY_CHOICES = list(EmergencyCase.Priority.choices)


class DateTimeInput(forms.DateTimeInput):
    input_type = 'datetime-local'


class RegisterForm(forms.Form):
    patient_id = forms.CharField(label='Patient ID', required=False, max_length=10, widget=forms.TextInput(attrs={'autocomplete': 'off', 'placeholder': 'for example P001'}),
                                 help_text='Leave blank for a walk-in who is not registered.')
    patient_name = forms.CharField(label='Walk-in name', required=False, max_length=120, help_text='Used only when there is no patient ID.')
    reason = forms.CharField(label='Reported reason', max_length=200)
    priority = forms.ChoiceField(label='Priority', choices=[('', 'Choose...')] + PRIORITY_CHOICES)
    arrival_time = forms.DateTimeField(label='Arrival time', required=False, widget=DateTimeInput(format='%Y-%m-%dT%H:%M'),
                                       input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M'], help_text='Leave blank for now.',
                                       error_messages={'invalid': 'Arrival time must be written YYYY-MM-DD HH:MM, for example 2030-01-07 14:30.'})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.patient = None

    def clean_reason(self):
        reason = self.cleaned_data['reason'].strip()
        if not reason:
            raise forms.ValidationError('Reported reason cannot be blank.')
        return reason

    def clean(self):
        data = super().clean()
        code = (data.get('patient_id') or '').strip()
        if code:
            self.patient = Patient.objects.filter(patient_id__iexact=code).first()
            if self.patient is None:
                self.add_error('patient_id', 'Patient not found.')
        elif not (data.get('patient_name') or '').strip() and 'patient_name' not in self.errors:
            self.add_error('patient_name', "Enter a patient ID, or the patient's name for a walk-in.")
        return data


class AssignForm(forms.Form):
    doctor = forms.ModelChoiceField(label='Doctor', queryset=Doctor.objects.none(), empty_label='Choose...')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['doctor'].queryset = Doctor.objects.filter(status=Doctor.Status.ACTIVE).order_by('name')
        self.fields['doctor'].label_from_instance = lambda d: f'{d.name} ({d.specialization})'


class PriorityForm(forms.Form):
    priority = forms.ChoiceField(label='New priority', choices=PRIORITY_CHOICES)


class TransferForm(forms.Form):
    destination = forms.CharField(label='Transfer to', max_length=120, error_messages={'required': 'Transfer destination cannot be blank.'})

    def clean_destination(self):
        value = self.cleaned_data['destination'].strip()
        if not value:
            raise forms.ValidationError('Transfer destination cannot be blank.')
        return value


class CloseForm(forms.Form):
    outcome = forms.CharField(label='Outcome note (optional)', required=False, max_length=200)
