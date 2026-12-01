from django.contrib import admin

from .models import Admission, Bed


@admin.register(Bed)
class BedAdmin(admin.ModelAdmin):
    list_display = ('bed_id', 'ward', 'room', 'bed_type', 'status')
    list_filter = ('status', 'bed_type', 'ward')


@admin.register(Admission)
class AdmissionAdmin(admin.ModelAdmin):
    list_display = ('admission_id', 'patient', 'bed', 'doctor', 'admission_date', 'discharge_date', 'status', 'room_charge')
    list_filter = ('status',)
    search_fields = ('admission_id', 'patient__name')
    list_select_related = ('patient', 'bed', 'doctor')
