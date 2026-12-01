from django.contrib import admin

from .models import Medicine, StockMovement


@admin.register(Medicine)
class MedicineAdmin(admin.ModelAdmin):
    list_display = ('medicine_id', 'name', 'category', 'price', 'quantity', 'expiry_date')
    list_filter = ('category',)
    search_fields = ('medicine_id', 'name')


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ('movement_id', 'date', 'medicine', 'kind', 'quantity', 'balance_after', 'reference')
    list_filter = ('kind',)
    search_fields = ('movement_id', 'medicine__name', 'reference')
    list_select_related = ('medicine',)
