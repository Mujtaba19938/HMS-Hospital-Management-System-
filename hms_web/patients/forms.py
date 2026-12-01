from django import forms

from .models import Patient


class PatientForm(forms.ModelForm):
    """Register or edit a patient. The ID, registration date and status are not on the form, so every
    appointment, visit, admission and bill stays linked to the same person (the notebook's rule)."""

    class Meta:
        model = Patient
        fields = ['name', 'age', 'gender', 'blood_group', 'contact', 'address', 'emergency_contact']
        labels = {'emergency_contact': 'Emergency contact (optional)', 'address': 'Address (optional)'}
        widgets = {
            'age': forms.NumberInput(attrs={'min': 1, 'max': 130, 'inputmode': 'numeric'}),
            'contact': forms.TextInput(attrs={'inputmode': 'numeric', 'autocomplete': 'off'}),
            'emergency_contact': forms.TextInput(attrs={'inputmode': 'numeric', 'autocomplete': 'off'}),
        }
        help_texts = {'contact': 'Digits only, 10 to 15 digits.', 'emergency_contact': 'Digits only, 10 to 15 digits, or leave blank.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ('gender', 'blood_group'):
            self.fields[name].choices = [('', 'Choose...')] + [c for c in self.fields[name].choices if c[0] != '']

    def clean_name(self):
        name = ' '.join(self.cleaned_data['name'].split())
        if not name:
            raise forms.ValidationError('Name cannot be blank.')
        return name

    def clean_age(self):
        age = self.cleaned_data['age']
        if age > 130:
            raise forms.ValidationError('Age must be a realistic whole number (1 to 130).')
        return age
