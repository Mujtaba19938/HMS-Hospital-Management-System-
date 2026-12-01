"""Emergency case rules, ported from the notebook's section 12. This is a practice simulation, not real triage.
Functions raise `EmergencyError` with a message that can be shown; a failed step saves nothing.

Status moves (anything else is refused): Waiting -> Assigned, Transferred, Closed; Assigned -> In Treatment,
Transferred, Closed (or assign a different doctor); In Treatment -> Transferred, Closed; Transferred -> Closed;
Closed -> nothing. The queue is Waiting, Assigned and In Treatment cases, most urgent first, then earliest arrival,
then the order they were registered.
"""
from django.db import transaction
from django.db.models import Case, IntegerField, Value, When
from django.utils import timezone

from doctors.models import Doctor

from .models import QUEUE_STATUSES, EmergencyCase

PRIORITIES = [p for p in EmergencyCase.Priority.values]            # most urgent first: Critical, High, Medium, Low
ALLOWED_MOVES = {
    'Waiting': ['Assigned', 'Transferred', 'Closed'],
    'Assigned': ['In Treatment', 'Transferred', 'Closed'],
    'In Treatment': ['Transferred', 'Closed'],
    'Transferred': ['Closed'],
    'Closed': [],
}


class EmergencyError(Exception):
    pass


def priority_rank():
    return Case(*[When(priority=p, then=Value(i)) for i, p in enumerate(PRIORITIES)], output_field=IntegerField())


def queue():
    """Open cases, most urgent first, then earliest arrival, then registration order."""
    return (EmergencyCase.objects.filter(status__in=QUEUE_STATUSES).select_related('doctor', 'patient')
            .annotate(rank=priority_rank()).order_by('rank', 'arrival_time', 'pk'))


def _stamp(moment):
    return timezone.localtime(moment).strftime('%Y-%m-%d %H:%M')


def register(patient, patient_name, reason, priority, arrival=None):
    """An existing patient, or (patient None) a walk-in with a name."""
    name = patient.name if patient else (patient_name or '').strip()
    if not name:
        raise EmergencyError("Enter a patient ID, or the patient's name for a walk-in.")
    reason = (reason or '').strip()
    if not reason:
        raise EmergencyError('Reported reason cannot be blank.')
    if priority not in PRIORITIES:
        raise EmergencyError('Priority must be one of: ' + ', '.join(PRIORITIES) + '.')
    arrival = arrival or timezone.now()
    return EmergencyCase.objects.create(patient=patient, patient_name=name, reason=reason, priority=priority, arrival_time=arrival,
                                        history=[f'Registered as {priority}, arrived {_stamp(arrival)}'])


def _locked(case):
    return EmergencyCase.objects.select_for_update().get(pk=case.pk)          # someone else may have changed it meanwhile


def _move(case, new_status, note):
    if new_status not in ALLOWED_MOVES[case.status]:
        raise EmergencyError(f'Cannot move a case from {case.status} to {new_status}.')
    case.status = new_status
    case.history = [*case.history, note]


def assign_doctor(case, doctor):
    with transaction.atomic():
        case = _locked(case)
        if case.status not in ('Waiting', 'Assigned'):
            raise EmergencyError(f'A doctor cannot be assigned while the case is {case.status}.')
        if doctor.status != Doctor.Status.ACTIVE:
            raise EmergencyError('Assigned doctor must be active.')
        case.doctor, case.status = doctor, EmergencyCase.Status.ASSIGNED
        case.history = [*case.history, f'Assigned to {doctor.name}']
        case.save(update_fields=['doctor', 'status', 'history'])
    return case


def start_treatment(case):
    with transaction.atomic():
        case = _locked(case)
        _move(case, 'In Treatment', 'Treatment started')
        case.save(update_fields=['status', 'history'])
    return case


def transfer(case, destination):
    destination = (destination or '').strip()
    if not destination:
        raise EmergencyError('Transfer destination cannot be blank.')
    with transaction.atomic():
        case = _locked(case)
        _move(case, 'Transferred', f'Transferred to {destination}')
        case.transfer_to = destination
        case.save(update_fields=['status', 'history', 'transfer_to'])
    return case


def close(case, outcome=''):
    outcome = (outcome or '').strip()
    with transaction.atomic():
        case = _locked(case)
        _move(case, 'Closed', 'Closed' + (f': {outcome}' if outcome else ''))
        case.save(update_fields=['status', 'history'])
    return case


def change_priority(case, priority):
    if priority not in PRIORITIES:
        raise EmergencyError('Priority must be one of: ' + ', '.join(PRIORITIES) + '.')
    with transaction.atomic():
        case = _locked(case)
        if case.status not in QUEUE_STATUSES:
            raise EmergencyError(f'Priority cannot be changed while the case is {case.status}.')
        old = case.priority
        case.priority = priority
        case.history = [*case.history, f'Priority changed from {old} to {priority}']
        case.save(update_fields=['priority', 'history'])
    return case, old
