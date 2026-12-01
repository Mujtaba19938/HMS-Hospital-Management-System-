from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from core.models import CodedModel


class Medicine(CodedModel):
    """A medicine in the catalogue. Its quantity only changes through stock movements."""

    code_field = 'medicine_id'
    code_prefix = 'M'

    medicine_id = models.CharField(max_length=10, unique=True, blank=True)
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=60)
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    quantity = models.PositiveIntegerField(default=0)
    expiry_date = models.DateField()
    supplier = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ['medicine_id']
        constraints = [
            models.CheckConstraint(condition=models.Q(price__gte=0), name='medicine_price_not_negative'),
        ]

    def __str__(self):
        return f'{self.medicine_id} {self.name}'


class StockMovement(CodedModel):
    """Every stock change leaves a movement, so the quantity can always be explained."""

    code_field = 'movement_id'
    code_prefix = 'MV'
    code_width = 4

    class Kind(models.TextChoices):
        OPENING = 'Opening stock', 'Opening stock'
        STOCK_IN = 'Stock in', 'Stock in'
        ISSUE = 'Issue'

    movement_id = models.CharField(max_length=12, unique=True, blank=True)
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name='movements')
    kind = models.CharField(max_length=15, choices=Kind)
    quantity = models.PositiveIntegerField()
    balance_after = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)    # the price at the time, for billing
    date = models.DateField()
    reference = models.CharField(max_length=30, blank=True)              # "SALE", "RX001#2", "Restock" ...
    performed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='stock_movements')

    class Meta:
        ordering = ['date', 'movement_id']
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name='movement_quantity_positive'),
        ]

    def __str__(self):
        return f'{self.movement_id} {self.kind} {self.quantity} of {self.medicine_id}'
