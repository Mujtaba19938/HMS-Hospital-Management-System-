from django.db import models

from core.models import CodedModel


class VisitRecord(CodedModel):
    """What happened at a visit. A Draft can be edited; a Completed record is only ever added to."""

    code_field = 'record_id'
    code_prefix = 'R'

    class Status(models.TextChoices):
        DRAFT = 'Draft'
        COMPLETED = 'Completed'

    record_id = models.CharField(max_length=10, unique=True, blank=True)
    patient = models.ForeignKey('patients.Patient', on_delete=models.PROTECT, related_name='visit_records')
    doctor = models.ForeignKey('doctors.Doctor', on_delete=models.PROTECT, related_name='visit_records')
    appointment = models.OneToOneField('appointments.Appointment', null=True, blank=True, on_delete=models.PROTECT,
                                       related_name='visit_record')
    visit_date = models.DateField()
    symptoms = models.TextField()
    observations = models.TextField(blank=True)
    diagnosis = models.TextField(blank=True)
    treatment_plan = models.TextField(blank=True)
    follow_up = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.DRAFT)
    addenda = models.JSONField(default=list, blank=True)   # dated notes added after completion

    class Meta:
        ordering = ['visit_date', 'record_id']

    def __str__(self):
        return f'{self.record_id} {self.patient_id} {self.visit_date} ({self.status})'


class Prescription(CodedModel):
    """The medicines prescribed at one visit."""

    code_field = 'prescription_id'
    code_prefix = 'RX'

    prescription_id = models.CharField(max_length=10, unique=True, blank=True)
    record = models.OneToOneField(VisitRecord, on_delete=models.CASCADE, related_name='prescription')

    class Meta:
        ordering = ['prescription_id']

    def __str__(self):
        return self.prescription_id


class PrescriptionItem(models.Model):
    """One line of a prescription. The medicine is free text, as in the notebook."""

    prescription = models.ForeignKey(Prescription, on_delete=models.CASCADE, related_name='items')
    line = models.PositiveSmallIntegerField()     # 1, 2, 3 ... within the prescription
    medicine = models.CharField(max_length=120)
    dosage = models.CharField(max_length=60)
    frequency = models.CharField(max_length=60)
    duration = models.CharField(max_length=60)
    instructions = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['prescription', 'line']
        constraints = [
            models.UniqueConstraint(fields=['prescription', 'line'], name='one_item_per_prescription_line'),
        ]

    def __str__(self):
        return f'{self.prescription_id}#{self.line} {self.medicine}'
