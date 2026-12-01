from django.contrib import admin

from .models import Patient


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ('patient_id', 'name', 'age', 'gender', 'blood_group', 'contact', 'registration_date', 'status')
    list_filter = ('status', 'gender', 'blood_group')
    search_fields = ('patient_id', 'name', 'contact')
