from django import forms

from doctors.models import Doctor
from patients.models import Patient

from . import services


def bookable_doctors():
    return [d for d in Doctor.objects.filter(status=Doctor.Status.ACTIVE).order_by('name') if services.is_bookable(d)]


class DateInput(forms.DateInput):
    input_type = 'date'


class BookForm(forms.Form):
    """Book an appointment. Every rule is checked together and nothing is saved unless all pass."""

    patient_id = forms.CharField(label='Patient ID', max_length=10, widget=forms.TextInput(attrs={'autocomplete': 'off', 'placeholder': 'for example P001'}),
                                 help_text='Find the ID on the Patients page.')
    doctor = forms.ModelChoiceField(label='Doctor', queryset=Doctor.objects.none(), empty_label='Choose...')
    date = forms.DateField(label='Date', widget=DateInput(format='%Y-%m-%d'),
                           error_messages={'invalid': 'Date must be a real date written YYYY-MM-DD, for example 2030-01-07.'})
    slot = forms.CharField(label='Time', max_length=5, widget=forms.TextInput(attrs={'autocomplete': 'off', 'placeholder': 'HH:MM', 'inputmode': 'numeric'}),
                           help_text='Pick one of the free times shown, or type it as HH:MM.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['doctor'].queryset = Doctor.objects.filter(pk__in=[d.pk for d in bookable_doctors()]).order_by('name')
        self.fields['doctor'].label_from_instance = lambda d: f'{d.name} ({d.specialization})'
        self.patient = None

    def clean_patient_id(self):
        code = self.cleaned_data['patient_id'].strip()
        self.patient = Patient.objects.filter(patient_id__iexact=code).first()
        if self.patient is None:
            raise forms.ValidationError('Patient not found.')
        if self.patient.status != Patient.Status.ACTIVE:
            raise forms.ValidationError('Patient record is not active.')
        return self.patient.patient_id

    def clean(self):
        data = super().clean()
        doctor, day, slot = data.get('doctor'), data.get('date'), data.get('slot')
        if doctor and day and slot:
            try:
                services.check_slot(doctor, day, slot)
            except services.AppointmentError as error:
                self.add_error('slot', str(error))
        return data


class RescheduleForm(forms.Form):
    date = forms.DateField(label='New date', widget=DateInput(format='%Y-%m-%d'),
                           error_messages={'invalid': 'Date must be a real date written YYYY-MM-DD, for example 2030-01-07.'})
    slot = forms.CharField(label='New time', max_length=5, widget=forms.TextInput(attrs={'autocomplete': 'off', 'placeholder': 'HH:MM', 'inputmode': 'numeric'}),
                           help_text='Pick one of the free times shown, or type it as HH:MM.')

    def __init__(self, *args, appointment, **kwargs):
        super().__init__(*args, **kwargs)
        self.appointment = appointment

    def clean(self):
        data = super().clean()
        if data.get('date') and data.get('slot'):
            try:
                services.check_slot(self.appointment.doctor, data['date'], data['slot'], ignore=self.appointment)
            except services.AppointmentError as error:
                self.add_error('slot', str(error))
        return data
