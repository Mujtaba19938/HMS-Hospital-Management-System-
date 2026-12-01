from django.core.validators import MinValueValidator
from django.db import models

from core.models import CodedModel
from core.validators import validate_phone, validate_time_slots, validate_weekdays


class Doctor(CodedModel):
    """A doctor profile with the days and time slots they can be booked for."""

    code_field = 'doctor_id'
    code_prefix = 'D'

    class Status(models.TextChoices):
        ACTIVE = 'Active'
        INACTIVE = 'Inactive'

    doctor_id = models.CharField(max_length=10, unique=True, blank=True)
    name = models.CharField(max_length=120)
    specialization = models.CharField(max_length=80)
    contact = models.CharField(max_length=15, validators=[validate_phone])
    fee = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    working_days = models.JSONField(default=list, blank=True, validators=[validate_weekdays])
    time_slots = models.JSONField(default=list, blank=True, validators=[validate_time_slots])
    status = models.CharField(max_length=10, choices=Status, default=Status.ACTIVE)

    class Meta:
        ordering = ['doctor_id']
        constraints = [
            models.CheckConstraint(condition=models.Q(fee__gte=0), name='doctor_fee_not_negative'),
        ]

    def __str__(self):
        return f'{self.doctor_id} {self.name}'

    @property
    def is_bookable(self):
        """Active, and with working days and time slots defined (the notebook's rule)."""
        return self.status == self.Status.ACTIVE and bool(self.working_days) and bool(self.time_slots)
