from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum

from core.models import CodedModel

ZERO = Decimal('0.00')


class Invoice(CodedModel):
    """A bill. ``total`` is saved; paid, balance and status are always worked out from the payments."""

    code_field = 'invoice_id'
    code_prefix = 'INV'

    class Status(models.TextChoices):
        UNPAID = 'Unpaid'
        PARTIALLY_PAID = 'Partially Paid', 'Partially Paid'
        PAID = 'Paid'

    invoice_id = models.CharField(max_length=10, unique=True, blank=True)
    patient = models.ForeignKey('patients.Patient', on_delete=models.PROTECT, related_name='invoices')
    date = models.DateField()
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    discount = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    total = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ['date', 'invoice_id']
        constraints = [
            models.CheckConstraint(condition=models.Q(discount__gte=0) & models.Q(discount__lte=models.F('subtotal')),
                                   name='discount_between_zero_and_subtotal'),
            models.CheckConstraint(condition=models.Q(total=models.F('subtotal') - models.F('discount')),
                                   name='total_is_subtotal_minus_discount'),
        ]

    def __str__(self):
        return f'{self.invoice_id} {self.patient_id} {self.total}'

    @property
    def paid(self):
        # SQLite adds decimal columns as floating-point numbers, which can leave tiny errors
        # (0.1 + 0.7 comes out as 0.7999999999999999). Rounding to cents makes the sum exact again,
        # so "paid >= total" is always a fair comparison. Do the same wherever money is summed.
        total = self.payments.aggregate(total=Sum('amount'))['total'] or ZERO
        return Decimal(total).quantize(ZERO)

    @property
    def balance(self):
        return self.total - self.paid

    @property
    def status(self):
        paid = self.paid
        if self.total == 0 or paid >= self.total:
            return self.Status.PAID
        if paid <= 0:
            return self.Status.UNPAID
        return self.Status.PARTIALLY_PAID


class InvoiceItem(models.Model):
    """One charge on an invoice. ``source`` records where an automatic charge came from."""

    class ChargeType(models.TextChoices):
        CONSULTATION = 'Consultation'
        ROOM = 'Room'
        MEDICINE = 'Medicine'
        LABORATORY = 'Laboratory'
        OTHER = 'Other'

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='items')
    charge_type = models.CharField(max_length=15, choices=ChargeType)
    description = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    # e.g. "appointment:A001", "admission:AD001", "movement:MV0007"; blank for a manual line
    source = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ['invoice', 'id']
        constraints = [
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name='charge_not_negative'),
            models.CheckConstraint(condition=models.Q(quantity__gte=1), name='charge_quantity_at_least_one'),
            # Every automatic charge can be billed only once.
            models.UniqueConstraint(fields=['source'], condition=~models.Q(source=''), name='each_charge_billed_once'),
        ]

    def __str__(self):
        return f'{self.invoice_id}: {self.description}'


class Payment(CodedModel):
    """Money received against an invoice. Revenue is always counted from payments."""

    code_field = 'payment_id'
    code_prefix = 'PAY'

    class Method(models.TextChoices):
        CASH = 'Cash'
        CARD = 'Card'
        BANK_TRANSFER = 'Bank Transfer', 'Bank Transfer'
        MOBILE_WALLET = 'Mobile Wallet', 'Mobile Wallet'

    payment_id = models.CharField(max_length=10, unique=True, blank=True)
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=15, choices=Method)
    date = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='recorded_payments')

    class Meta:
        ordering = ['date', 'payment_id']
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='payment_positive'),
        ]

    def __str__(self):
        return f'{self.payment_id} {self.amount} on {self.invoice_id}'
