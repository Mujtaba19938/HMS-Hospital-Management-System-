from django.db import models

from core.models import CodedModel

# These two lists are the notebook's rules, written as plain strings so the database constraint can use them.
ACTIVE_STATUSES = ('Booked', 'Checked-in')                    # can still be changed
SLOT_BLOCKING_STATUSES = ('Booked', 'Checked-in', 'Completed')  # keep the doctor's slot taken


class Appointment(CodedModel):
    """A consultation booked for a patient with a doctor at a date and time."""

    code_field = 'appointment_id'
    code_prefix = 'A'

    class Status(models.TextChoices):
        BOOKED = 'Booked'
        CHECKED_IN = 'Checked-in', 'Checked-in'
        COMPLETED = 'Completed'
        CANCELLED = 'Cancelled'
        NO_SHOW = 'No-show', 'No-show'

    appointment_id = models.CharField(max_length=10, unique=True, blank=True)
    patient = models.ForeignKey('patients.Patient', on_delete=models.PROTECT, related_name='appointments')
    doctor = models.ForeignKey('doctors.Doctor', on_delete=models.PROTECT, related_name='appointments')
    date = models.DateField()
    slot = models.TimeField()
    status = models.CharField(max_length=12, choices=Status, default=Status.BOOKED)
    history = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['date', 'slot', 'appointment_id']
        indexes = [models.Index(fields=['date', 'status'])]
        constraints = [
            # A doctor cannot have two appointments at the same date and time, unless the
            # earlier one was Cancelled or a No-show (those free the slot).
            models.UniqueConstraint(
                fields=['doctor', 'date', 'slot'],
                condition=models.Q(status__in=SLOT_BLOCKING_STATUSES),
                name='one_active_appointment_per_doctor_slot',
            ),
        ]

    def __str__(self):
        return f'{self.appointment_id} {self.date} {self.slot:%H:%M} ({self.status})'
