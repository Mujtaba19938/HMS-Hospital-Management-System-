from django.contrib import admin

from .models import Appointment


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ('appointment_id', 'date', 'slot', 'patient', 'doctor', 'status')
    list_filter = ('status', 'doctor', 'date')
    search_fields = ('appointment_id', 'patient__name', 'patient__patient_id')
    date_hierarchy = 'date'
    list_select_related = ('patient', 'doctor')
