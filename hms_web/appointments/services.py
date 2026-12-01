"""Appointment rules, ported from the notebook's section 07. Every function raises `AppointmentError`
with a message that can be shown to the person; nothing is half-saved.

Booking: the patient must be Active, the doctor Active with working days and time slots, the doctor must work on
that weekday and offer that time, and the doctor cannot have two Booked / Checked-in / Completed appointments at
the same date and time (Cancelled and No-show free the slot; the database enforces this too).
"""
import re
from datetime import time

from django.db import IntegrityError, transaction

from core.constants import WEEKDAYS
from doctors.models import Doctor
from patients.models import Patient

from .models import ACTIVE_STATUSES, SLOT_BLOCKING_STATUSES, Appointment

_SLOT = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)$')

# action: (who may do it is decided by the view; here only which statuses it starts from and where it ends)
TRANSITIONS = {
    'check-in': (('Booked',), 'Checked-in', 'check in'),
    'complete': (ACTIVE_STATUSES, 'Completed', 'complete'),
    'no-show': (('Booked',), 'No-show', 'mark no-show'),
    'cancel': (ACTIVE_STATUSES, 'Cancelled', 'cancel'),
}


class AppointmentError(Exception):
    pass


def parse_slot(text):
    """'09:30' -> time(9, 30). The notebook's rule: exactly HH:MM."""
    match = _SLOT.match(str(text).strip())
    if not match:
        raise AppointmentError('Time must be written HH:MM, for example 09:30.')
    return time(int(match.group(1)), int(match.group(2)))


def is_bookable(doctor):
    return doctor.status == Doctor.Status.ACTIVE and bool(doctor.working_days) and bool(doctor.time_slots)


def weekday_name(day):
    return WEEKDAYS[day.weekday()]


def slot_is_free(doctor, day, slot, ignore=None):
    taken = Appointment.objects.filter(doctor=doctor, date=day, slot=slot, status__in=SLOT_BLOCKING_STATUSES)
    if ignore is not None:
        taken = taken.exclude(pk=ignore.pk)
    return not taken.exists()


def free_slots(doctor, day, ignore=None):
    """The times (HH:MM) this doctor offers on that date that are still free; empty if they do not work that day."""
    if not is_bookable(doctor) or weekday_name(day) not in doctor.working_days:
        return []
    taken = set(Appointment.objects.filter(doctor=doctor, date=day, status__in=SLOT_BLOCKING_STATUSES)
                .exclude(pk=ignore.pk if ignore else None).values_list('slot', flat=True))
    return [slot for slot in sorted(doctor.time_slots) if parse_slot(slot) not in taken]


def check_slot(doctor, day, slot_text, ignore=None):
    """Returns the time to book, or raises AppointmentError saying exactly what is wrong."""
    if not is_bookable(doctor):
        raise AppointmentError(f'{doctor.name} cannot be booked: the doctor must be Active with working days and time slots.')
    slot = parse_slot(slot_text)
    if weekday_name(day) not in doctor.working_days:
        raise AppointmentError(f'{doctor.name} does not work on {weekday_name(day)}.')
    if f'{slot:%H:%M}' not in doctor.time_slots:
        raise AppointmentError(f'{slot:%H:%M} is not one of {doctor.name}\'s time slots.')
    if not slot_is_free(doctor, day, slot, ignore):
        raise AppointmentError('Doctor is unavailable for this slot: it is already booked.')
    return slot


def _save_or_clash(appointment):
    """The database refuses a second active appointment in a slot, so two people booking at once cannot both win."""
    try:
        with transaction.atomic():
            appointment.save()
    except IntegrityError:
        raise AppointmentError('Doctor is unavailable for this slot: it was just booked by someone else.') from None


def book(patient, doctor, day, slot_text):
    if patient.status != Patient.Status.ACTIVE:
        raise AppointmentError('Patient record is not active.')
    slot = check_slot(doctor, day, slot_text)
    appointment = Appointment(patient=patient, doctor=doctor, date=day, slot=slot, history=[f'Booked for {day} {slot:%H:%M}'])
    _save_or_clash(appointment)
    return appointment


def reschedule(appointment, day, slot_text):
    if appointment.status not in ACTIVE_STATUSES:
        raise AppointmentError(f'Only Booked or Checked-in appointments can be rescheduled (this one is {appointment.status}).')
    slot = check_slot(appointment.doctor, day, slot_text, ignore=appointment)
    if day == appointment.date and slot == appointment.slot:
        raise AppointmentError('The appointment is already at that date and time.')
    appointment.history = [*appointment.history,
                           f'Rescheduled from {appointment.date} {appointment.slot:%H:%M} to {day} {slot:%H:%M}']
    appointment.date, appointment.slot = day, slot
    _save_or_clash(appointment)
    return appointment


def change_status(appointment, action):
    try:
        allowed_from, new_status, verb = TRANSITIONS[action]
    except KeyError:
        raise AppointmentError('That action does not exist.') from None
    with transaction.atomic():
        fresh = Appointment.objects.select_for_update().get(pk=appointment.pk)        # someone else may have changed it
        if fresh.status not in allowed_from:
            raise AppointmentError(f'Cannot {verb}: the appointment is {fresh.status}.')
        fresh.status = new_status
        fresh.history = [*fresh.history, f'Status changed to {new_status}']
        fresh.save(update_fields=['status', 'history'])
    return fresh
