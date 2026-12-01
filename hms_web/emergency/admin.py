from django.contrib import admin

from .models import EmergencyCase


@admin.register(EmergencyCase)
class EmergencyCaseAdmin(admin.ModelAdmin):
    list_display = ('case_id', 'priority', 'arrival_time', 'patient_name', 'reason', 'doctor', 'status')
    list_filter = ('priority', 'status')
    search_fields = ('case_id', 'patient_name', 'reason')
