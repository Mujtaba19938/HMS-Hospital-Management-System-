from django.db import models

from core.models import CodedModel

# Cases in these statuses are shown in the active queue. Closed cases never are, and
# (as in the notebook) Transferred cases have left, so they are not queued either.
QUEUE_STATUSES = ('Waiting', 'Assigned', 'In Treatment')


class EmergencyCase(CodedModel):
    """An emergency arrival. The patient is an existing record or an unregistered walk-in."""

    code_field = 'case_id'
    code_prefix = 'E'

    class Priority(models.TextChoices):
        CRITICAL = 'Critical'
        HIGH = 'High'
        MEDIUM = 'Medium'
        LOW = 'Low'

    class Status(models.TextChoices):
        WAITING = 'Waiting'
        ASSIGNED = 'Assigned'
        IN_TREATMENT = 'In Treatment', 'In Treatment'
        TRANSFERRED = 'Transferred'
        CLOSED = 'Closed'

    case_id = models.CharField(max_length=10, unique=True, blank=True)
    patient = models.ForeignKey('patients.Patient', null=True, blank=True, on_delete=models.PROTECT,
                                related_name='emergency_cases')     # empty for a walk-in
    patient_name = models.CharField(max_length=120)
    reason = models.CharField(max_length=200)
    priority = models.CharField(max_length=10, choices=Priority)
    arrival_time = models.DateTimeField()
    doctor = models.ForeignKey('doctors.Doctor', null=True, blank=True, on_delete=models.PROTECT,
                               related_name='emergency_cases')
    status = models.CharField(max_length=12, choices=Status, default=Status.WAITING)
    transfer_to = models.CharField(max_length=120, blank=True)
    history = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['arrival_time', 'case_id']

    def __str__(self):
        return f'{self.case_id} {self.priority} ({self.status})'
