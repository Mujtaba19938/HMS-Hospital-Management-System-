from django.contrib import admin

from .models import Invoice, InvoiceItem, Payment


class InvoiceItemInline(admin.TabularInline):
    model = InvoiceItem
    extra = 0


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ('invoice_id', 'date', 'patient', 'total', 'paid', 'balance', 'status')
    search_fields = ('invoice_id', 'patient__name')
    list_select_related = ('patient',)
    inlines = [InvoiceItemInline]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('payment_id', 'date', 'invoice', 'amount', 'method')
    list_filter = ('method',)
    search_fields = ('payment_id', 'invoice__invoice_id')
    list_select_related = ('invoice',)
