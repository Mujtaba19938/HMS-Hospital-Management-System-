from datetime import date

from django import forms

from doctors.models import Doctor
from patients.models import Patient

from . import services
from .models import Admission, Bed


class DateInput(forms.DateInput):
    input_type = 'date'


DATE_ERRORS = {'invalid': 'Date must be a real date written YYYY-MM-DD, for example 2030-01-07.'}


class AdmitForm(forms.Form):
    patient_id = forms.CharField(label='Patient ID', max_length=10, widget=forms.TextInput(attrs={'autocomplete': 'off', 'placeholder': 'for example P001'}),
                                 help_text='Find the ID on the Patients page.')
    bed = forms.ModelChoiceField(label='Bed', queryset=Bed.objects.none(), empty_label='Choose...')
    doctor = forms.ModelChoiceField(label='Responsible doctor', queryset=Doctor.objects.none(), empty_label='Choose...')
    reason = forms.CharField(label='Reason for admission', max_length=200)
    admission_date = forms.DateField(label='Admission date', widget=DateInput(format='%Y-%m-%d'), error_messages=DATE_ERRORS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['bed'].queryset = Bed.objects.filter(status=Bed.Status.AVAILABLE).order_by('bed_id')
        self.fields['bed'].label_from_instance = lambda b: f'{b.bed_id}: {b.ward}, room {b.room} ({b.bed_type})'
        self.fields['doctor'].queryset = Doctor.objects.filter(status=Doctor.Status.ACTIVE).order_by('name')
        self.fields['doctor'].label_from_instance = lambda d: f'{d.name} ({d.specialization})'
        self.fields['admission_date'].initial = date.today()
        self.patient = None

    def clean_patient_id(self):
        code = self.cleaned_data['patient_id'].strip()
        self.patient = Patient.objects.filter(patient_id__iexact=code).first()
        if self.patient is None:
            raise forms.ValidationError('Patient not found.')
        if self.patient.status != Patient.Status.ACTIVE:
            raise forms.ValidationError('Patient record is not active.')
        if services.active_admission(self.patient):
            raise forms.ValidationError('Patient already has an active admission.')
        return self.patient.patient_id

    def clean_reason(self):
        reason = self.cleaned_data['reason'].strip()
        if not reason:
            raise forms.ValidationError('Reason for admission cannot be blank.')
        return reason


class DischargeForm(forms.Form):
    discharge_date = forms.DateField(label='Discharge date', widget=DateInput(format='%Y-%m-%d'), error_messages=DATE_ERRORS)

    def __init__(self, *args, admission, **kwargs):
        super().__init__(*args, **kwargs)
        self.admission = admission
        self.fields['discharge_date'].initial = date.today()

    def clean_discharge_date(self):
        day = self.cleaned_data['discharge_date']
        if day < self.admission.admission_date:
            raise forms.ValidationError('Discharge date cannot be before the admission date.')
        return day


class BedForm(forms.ModelForm):
    """Add a bed. The ID is meaningful (B101), so it is typed in; it must be new."""

    class Meta:
        model = Bed
        fields = ['bed_id', 'ward', 'room', 'bed_type']
        labels = {'bed_id': 'Bed ID', 'bed_type': 'Bed type'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['bed_type'].choices = [('', 'Choose...')] + [c for c in self.fields['bed_type'].choices if c[0] != '']

    def clean_bed_id(self):
        code = self.cleaned_data['bed_id'].strip()
        if not code:
            raise forms.ValidationError('Bed ID cannot be blank.')
        if Bed.objects.filter(bed_id__iexact=code).exists():
            raise forms.ValidationError(f'Bed ID {code} already exists.')
        return code

    def clean_ward(self):
        return self._not_blank('ward', 'Ward')

    def clean_room(self):
        return self._not_blank('room', 'Room')

    def _not_blank(self, name, label):
        value = self.cleaned_data[name].strip()
        if not value:
            raise forms.ValidationError(f'{label} cannot be blank.')
        return value
