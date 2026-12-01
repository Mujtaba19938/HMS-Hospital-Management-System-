from django.db import models

from core.models import CodedModel


class Bed(models.Model):
    """A hospital bed. The ID is meaningful (B101), so it is typed in, not generated."""

    class BedType(models.TextChoices):
        GENERAL = 'General'
        SEMI_PRIVATE = 'Semi-Private', 'Semi-Private'
        PRIVATE = 'Private'
        ICU = 'ICU'

    class Status(models.TextChoices):
        AVAILABLE = 'Available'
        OCCUPIED = 'Occupied'
        MAINTENANCE = 'Maintenance'

    bed_id = models.CharField(max_length=10, unique=True)
    ward = models.CharField(max_length=60)
    room = models.CharField(max_length=20)
    bed_type = models.CharField(max_length=15, choices=BedType)
    status = models.CharField(max_length=12, choices=Status, default=Status.AVAILABLE)

    class Meta:
        ordering = ['bed_id']

    def __str__(self):
        return f'{self.bed_id} ({self.bed_type}, {self.status})'


class Admission(CodedModel):
    """An inpatient stay. Room days and charge are saved when the patient is discharged."""

    code_field = 'admission_id'
    code_prefix = 'AD'

    class Status(models.TextChoices):
        ADMITTED = 'Admitted'
        DISCHARGED = 'Discharged'

    admission_id = models.CharField(max_length=10, unique=True, blank=True)
    patient = models.ForeignKey('patients.Patient', on_delete=models.PROTECT, related_name='admissions')
    bed = models.ForeignKey(Bed, on_delete=models.PROTECT, related_name='admissions')
    doctor = models.ForeignKey('doctors.Doctor', on_delete=models.PROTECT, related_name='admissions')
    admission_date = models.DateField()
    reason = models.CharField(max_length=200)
    status = models.CharField(max_length=12, choices=Status, default=Status.ADMITTED)
    discharge_date = models.DateField(null=True, blank=True)
    room_days = models.PositiveSmallIntegerField(default=0)
    daily_rate = models.DecimalField(max_digits=10, decimal_places=2)    # the bed type's rate when admitted
    room_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    class Meta:
        ordering = ['admission_date', 'admission_id']
        constraints = [
            # A patient cannot have two active admissions, and an occupied bed cannot be assigned again.
            models.UniqueConstraint(fields=['patient'], condition=models.Q(status='Admitted'),
                                    name='one_active_admission_per_patient'),
            models.UniqueConstraint(fields=['bed'], condition=models.Q(status='Admitted'),
                                    name='one_active_admission_per_bed'),
            # Discharge cannot be before admission.
            models.CheckConstraint(
                condition=models.Q(discharge_date__isnull=True) | models.Q(discharge_date__gte=models.F('admission_date')),
                name='discharge_not_before_admission',
            ),
        ]

    def __str__(self):
        return f'{self.admission_id} {self.patient_id} bed {self.bed_id} ({self.status})'
