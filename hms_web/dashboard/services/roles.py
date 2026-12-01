"""Home pages for the roles other than Admin, from the notebook's section 14 role dashboards:

  Doctor        my appointments, patient details, visit records and prescriptions, emergency cases
  Receptionist  patients, appointments, admissions, billing, emergency intake
  Pharmacist    pharmacy (stock, prescriptions to dispense, alerts), low-stock report
  Patient       my profile, my appointments, my prescriptions (medicines only, never the diagnosis), my bills

Like the rest of `dashboard/services`, nothing is stored and there is no web code. Every function takes `today`
so tests can fix the date, and each one runs a fixed number of queries however many records there are.
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from appointments.models import Appointment
from billing.models import Invoice
from clinical.models import Prescription, VisitRecord
from emergency.models import QUEUE_STATUSES, EmergencyCase
from emergency.services import priority_rank
from inpatient.models import Admission
from pharmacy.models import StockMovement
from pharmacy.services import reference_for

from .ranges import cents
from .widgets import alerts, bed_occupancy

UPCOMING_DAYS = 7          # "coming up" means the next seven days after today
LIST_LIMIT = 8             # rows shown in a short list on a home page
OPEN_APPOINTMENTS = (Appointment.Status.BOOKED, Appointment.Status.CHECKED_IN)
ZERO = Decimal('0')


def invoice_state(total, paid):
    """The notebook's invoice_status rule (section 11)."""
    if total == 0 or paid >= total:
        return 'Paid'
    return 'Unpaid' if paid <= 0 else 'Partially Paid'


def _with_paid(invoices):
    return invoices.annotate(paid_sum=Coalesce(Sum('payments__amount'), Value(ZERO), output_field=DecimalField()))


def _bill_rows(invoices):
    rows = []
    for invoice in invoices:
        paid = cents(invoice.paid_sum)
        rows.append({'invoice': invoice, 'paid': paid, 'balance': invoice.total - paid, 'state': invoice_state(invoice.total, paid)})
    return rows


def _status_counts(queryset):
    counts = {value: 0 for value in Appointment.Status.values}
    for row in queryset.order_by().values('status').annotate(n=Count('pk')):
        counts[row['status']] = row['n']
    return counts


def _queue(extra=Q()):
    return (EmergencyCase.objects.filter(Q(status__in=QUEUE_STATUSES) & extra).select_related('doctor', 'patient')
            .annotate(rank=priority_rank()).order_by('rank', 'arrival_time', 'pk'))


# ------------------------------------------------------------------------------------------------ doctor

def doctor_home(doctor, today=None):
    """A doctor's own day. `doctor` is the Doctor record linked to the login (None if it is not linked)."""
    today = today or timezone.localdate()
    if doctor is None:
        return {'error': 'This login is not linked to a doctor record, so there is nothing of your own to show. Ask an Admin to link it.'}
    own = Appointment.objects.filter(doctor=doctor).select_related('patient')
    todays = list(own.filter(date=today).order_by('slot'))
    counts = {value: sum(1 for a in todays if a.status == value) for value in Appointment.Status.values}
    upcoming = own.filter(date__gt=today, date__lte=today + timedelta(days=UPCOMING_DAYS), status__in=OPEN_APPOINTMENTS)
    drafts = VisitRecord.objects.filter(doctor=doctor, status=VisitRecord.Status.DRAFT).select_related('patient').order_by('visit_date', 'record_id')
    recent = (VisitRecord.objects.filter(doctor=doctor, status=VisitRecord.Status.COMPLETED).select_related('patient', 'prescription')
              .order_by('-visit_date', '-record_id')[:LIST_LIMIT])
    return {
        'doctor': doctor,
        'today_list': todays, 'today_counts': counts, 'today_total': len(todays),
        'waiting': counts[Appointment.Status.CHECKED_IN], 'still_to_come': counts[Appointment.Status.BOOKED],
        'upcoming': list(upcoming.order_by('date', 'slot')[:LIST_LIMIT]), 'upcoming_total': upcoming.count(),
        'drafts': list(drafts[:LIST_LIMIT]), 'drafts_total': drafts.count(),
        'recent_visits': list(recent),
        'my_cases': list(_queue(Q(doctor=doctor))),
        'unassigned_cases': _queue(Q(status=EmergencyCase.Status.WAITING)).count(),
    }


# ----------------------------------------------------------------------------------------- receptionist

def receptionist_home(today=None):
    """The front desk: today's arrivals, beds, money still owed and the emergency queue."""
    today = today or timezone.localdate()
    todays = Appointment.objects.filter(date=today)
    counts = _status_counts(todays)
    to_arrive = todays.filter(status=Appointment.Status.BOOKED).select_related('patient', 'doctor').order_by('slot', 'appointment_id')
    unpaid = [row for row in _bill_rows(_with_paid(Invoice.objects.select_related('patient')).order_by('date', 'invoice_id'))
              if row['state'] != 'Paid']
    queue = _queue()
    return {
        'today_counts': counts, 'today_total': sum(counts.values()),
        'checked_in': counts[Appointment.Status.CHECKED_IN], 'completed': counts[Appointment.Status.COMPLETED],
        'missed': counts[Appointment.Status.NO_SHOW], 'cancelled': counts[Appointment.Status.CANCELLED],
        'to_arrive': list(to_arrive[:LIST_LIMIT]), 'to_arrive_total': counts[Appointment.Status.BOOKED],
        'beds': bed_occupancy(),
        'current_admissions': Admission.objects.filter(status=Admission.Status.ADMITTED).count(),
        'admitted_today': Admission.objects.filter(admission_date=today).count(),
        'unpaid': unpaid[:LIST_LIMIT], 'unpaid_total': len(unpaid), 'outstanding': sum((r['balance'] for r in unpaid), ZERO),
        'queue': list(queue[:LIST_LIMIT]), 'queue_total': queue.count(),
        'waiting_cases': queue.filter(status=EmergencyCase.Status.WAITING).count(),
    }


# ------------------------------------------------------------------------------------------- pharmacist

def pending_prescriptions(limit=LIST_LIMIT):
    """Prescriptions from completed visits that still have lines nobody has dispensed, oldest visit first.
    Returns (rows for the first `limit` prescriptions, how many prescriptions are waiting, how many lines)."""
    prescriptions = (Prescription.objects.filter(record__status=VisitRecord.Status.COMPLETED)
                     .select_related('record__patient', 'record__doctor').prefetch_related('items')
                     .order_by('record__visit_date', 'prescription_id'))
    issued = set(StockMovement.objects.filter(kind=StockMovement.Kind.ISSUE, reference__startswith='RX').values_list('reference', flat=True))
    rows, lines = [], 0
    for prescription in prescriptions:
        waiting = [item for item in prescription.items.all() if reference_for(prescription, item.line) not in issued]
        if waiting:
            lines += len(waiting)
            rows.append({'rx': prescription, 'waiting': waiting, 'total_lines': len(prescription.items.all())})
    return rows[:limit], len(rows), lines


def pharmacist_home(today=None):
    today = today or timezone.localdate()
    found = alerts(today)
    rows, waiting_total, waiting_lines = pending_prescriptions()
    issued_today = StockMovement.objects.filter(kind=StockMovement.Kind.ISSUE, date=today).aggregate(n=Count('pk'), units=Sum('quantity'))
    return {
        'low_stock': found['low_stock'], 'expired': found['expired'], 'expiring_soon': found['expiring_soon'],
        'pending': rows, 'pending_total': waiting_total, 'pending_lines': waiting_lines,
        'issued_today': issued_today['n'], 'units_today': issued_today['units'] or 0,
    }


# ---------------------------------------------------------------------------------------------- patient

def patient_portal(patient, today=None):
    """What a patient may see about themselves. The diagnosis and visit notes are never included."""
    today = today or timezone.localdate()
    if patient is None:
        return {'error': 'This login is not linked to a patient record. Please ask the reception desk to link it.'}
    appointments = list(Appointment.objects.filter(patient=patient).select_related('doctor').order_by('date', 'slot'))
    upcoming = [a for a in appointments if a.date >= today and a.status in OPEN_APPOINTMENTS]
    past = [a for a in reversed(appointments) if a not in upcoming]

    prescriptions = (Prescription.objects.filter(record__patient=patient, record__status=VisitRecord.Status.COMPLETED)
                     .select_related('record__doctor').prefetch_related('items').order_by('-record__visit_date', '-prescription_id'))
    issued = set(StockMovement.objects.filter(kind=StockMovement.Kind.ISSUE, reference__startswith='RX').values_list('reference', flat=True))
    medicines = [{'id': rx.prescription_id, 'visit_date': rx.record.visit_date, 'doctor': rx.record.doctor.name,
                  'items': [{'item': item, 'dispensed': reference_for(rx, item.line) in issued} for item in rx.items.all()]}
                 for rx in prescriptions]

    bills = _bill_rows(_with_paid(Invoice.objects.filter(patient=patient)).order_by('-date', '-invoice_id'))
    return {
        'patient': patient, 'upcoming': upcoming, 'past': past[:LIST_LIMIT], 'past_total': len(past),
        'prescriptions': medicines, 'bills': bills,
        'owed': sum((b['balance'] for b in bills if b['balance'] > 0), ZERO),
        'admission': Admission.objects.filter(patient=patient, status=Admission.Status.ADMITTED).select_related('bed').first(),
    }
