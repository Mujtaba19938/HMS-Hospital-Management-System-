from django.contrib import admin

from .models import Prescription, PrescriptionItem, VisitRecord


class PrescriptionItemInline(admin.TabularInline):
    model = PrescriptionItem
    extra = 0


@admin.register(Prescription)
class PrescriptionAdmin(admin.ModelAdmin):
    list_display = ('prescription_id', 'record')
    inlines = [PrescriptionItemInline]


@admin.register(VisitRecord)
class VisitRecordAdmin(admin.ModelAdmin):
    list_display = ('record_id', 'visit_date', 'patient', 'doctor', 'diagnosis', 'status')
    list_filter = ('status', 'doctor')
    search_fields = ('record_id', 'patient__name', 'diagnosis')
    list_select_related = ('patient', 'doctor')
