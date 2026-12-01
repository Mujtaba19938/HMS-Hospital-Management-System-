from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from core.models import CodedModel
from core.validators import validate_optional_phone, validate_phone


class Patient(CodedModel):
    """A person registered at the hospital. Archived instead of deleted."""

    code_field = 'patient_id'
    code_prefix = 'P'

    class Gender(models.TextChoices):
        MALE = 'Male'
        FEMALE = 'Female'
        OTHER = 'Other'

    class BloodGroup(models.TextChoices):
        A_POS = 'A+', 'A+'
        A_NEG = 'A-', 'A-'
        B_POS = 'B+', 'B+'
        B_NEG = 'B-', 'B-'
        AB_POS = 'AB+', 'AB+'
        AB_NEG = 'AB-', 'AB-'
        O_POS = 'O+', 'O+'
        O_NEG = 'O-', 'O-'

    class Status(models.TextChoices):
        ACTIVE = 'Active'
        ARCHIVED = 'Archived'

    patient_id = models.CharField(max_length=10, unique=True, blank=True)
    name = models.CharField(max_length=120)
    age = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    gender = models.CharField(max_length=10, choices=Gender)
    blood_group = models.CharField(max_length=3, choices=BloodGroup)
    contact = models.CharField(max_length=15, validators=[validate_phone])
    address = models.CharField(max_length=200, blank=True)
    emergency_contact = models.CharField(max_length=15, blank=True, validators=[validate_optional_phone])
    registration_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=10, choices=Status, default=Status.ACTIVE)

    class Meta:
        ordering = ['patient_id']

    def __str__(self):
        return f'{self.patient_id} {self.name}'
