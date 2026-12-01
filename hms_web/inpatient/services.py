"""Admissions, discharge and beds: the notebook's section 09 rules. Every function raises `InpatientError`
with a message that can be shown to the person; a failed step saves nothing.

Admit: patient Active and not already admitted, doctor Active, a reason, a bed that is Available.
Discharge: only an admitted patient, not before the admission date; billable days = days between the dates
(at least 1); room charge = days x the daily rate saved on the admission; the bed becomes Available again.
Beds: Admin only; only an Available bed can go under maintenance.
"""
from datetime import date

from django.db import IntegrityError, transaction

from core.constants import BED_RATES
from doctors.models import Doctor
from patients.models import Patient

from .models import Admission, Bed


class InpatientError(Exception):
    pass


def billable_days(admitted, discharged):
    """Days between the dates, at least 1 (a same-day stay is one day)."""
    return max(1, (discharged - admitted).days)


def room_charge(admission, discharged):
    days = billable_days(admission.admission_date, discharged)
    return days, days * admission.daily_rate


def active_admission(patient):
    return Admission.objects.filter(patient=patient, status=Admission.Status.ADMITTED).first()


def admit(patient, bed, doctor, reason, admission_date=None):
    reason = (reason or '').strip()
    if patient.status != Patient.Status.ACTIVE:
        raise InpatientError('Patient record is not active.')
    if doctor.status != Doctor.Status.ACTIVE:
        raise InpatientError('Responsible doctor is not active.')
    if not reason:
        raise InpatientError('Reason for admission cannot be blank.')
    try:
        with transaction.atomic():
            bed = Bed.objects.select_for_update().get(pk=bed.pk)           # two people cannot take the same bed
            if active_admission(patient) is not None:
                raise InpatientError('Patient already has an active admission.')
            if bed.status == Bed.Status.OCCUPIED:
                raise InpatientError(f'Bed {bed.bed_id} is already occupied.')
            if bed.status == Bed.Status.MAINTENANCE:
                raise InpatientError(f'Bed {bed.bed_id} is under maintenance.')
            admission = Admission.objects.create(
                patient=patient, bed=bed, doctor=doctor, reason=reason, admission_date=admission_date or date.today(),
                daily_rate=BED_RATES[bed.bed_type])
            bed.status = Bed.Status.OCCUPIED
            bed.save(update_fields=['status'])
    except IntegrityError:
        raise InpatientError('That bed or patient was just taken by someone else. Please check and try again.') from None
    return admission


def discharge(admission, discharge_date=None):
    discharge_date = discharge_date or date.today()
    with transaction.atomic():
        fresh = Admission.objects.select_for_update().select_related('bed').get(pk=admission.pk)
        if fresh.status != Admission.Status.ADMITTED:
            raise InpatientError('Patient is not currently admitted.')
        if discharge_date < fresh.admission_date:
            raise InpatientError('Discharge date cannot be before the admission date.')
        fresh.room_days, fresh.room_charge = room_charge(fresh, discharge_date)
        fresh.discharge_date = discharge_date
        fresh.status = Admission.Status.DISCHARGED
        fresh.save(update_fields=['room_days', 'room_charge', 'discharge_date', 'status'])
        fresh.bed.status = Bed.Status.AVAILABLE
        fresh.bed.save(update_fields=['status'])
    return fresh


def set_maintenance(bed, under_maintenance):
    with transaction.atomic():
        bed = Bed.objects.select_for_update().get(pk=bed.pk)
        if under_maintenance:
            if bed.status == Bed.Status.OCCUPIED:
                raise InpatientError('An occupied bed cannot be put under maintenance.')
            if bed.status == Bed.Status.MAINTENANCE:
                raise InpatientError('Bed is already under maintenance.')
            bed.status = Bed.Status.MAINTENANCE
        else:
            if bed.status != Bed.Status.MAINTENANCE:
                raise InpatientError('Bed is not under maintenance.')
            bed.status = Bed.Status.AVAILABLE
        bed.save(update_fields=['status'])
    return bed
