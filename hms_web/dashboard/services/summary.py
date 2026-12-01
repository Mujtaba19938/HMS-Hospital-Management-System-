"""The notebook's section 13, ported: the admin dashboard snapshot and the date-range report.

Every figure is calculated from the stored records; nothing is kept separately. The rules are the notebook's:
  * a cancelled appointment is never counted as completed,
  * money received comes from payments, not from invoice totals,
  * every date filter is inclusive at both ends and applied the same way.
"""
from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment
from billing.models import Invoice, Payment
from core.constants import EXPIRY_WARNING_DAYS, LOW_STOCK_THRESHOLD
from doctors.models import Doctor
from emergency.models import QUEUE_STATUSES, EmergencyCase
from inpatient.models import Admission, Bed
from patients.models import Patient
from pharmacy.models import Medicine, StockMovement

from .ranges import DateRange, cents


def count_by(queryset, field, allowed_values):
    """Counts per value of `field`, starting every allowed value at 0 (so a missing status shows 0, not nothing)."""
    counts = {value: 0 for value in allowed_values}
    for row in queryset.order_by().values(field).annotate(n=Count('pk')):
        if row[field] in counts:
            counts[row[field]] = row['n']
    return counts


def invoice_status_counts():
    """Paid / Partially Paid / Unpaid, decided from each invoice's total and what was paid on it."""
    counts = {'Unpaid': 0, 'Partially Paid': 0, 'Paid': 0}
    paid_by_invoice = Invoice.objects.order_by().annotate(paid_sum=Sum('payments__amount')).values_list('total', 'paid_sum')
    for total, paid in paid_by_invoice:
        paid = cents(paid)
        if total == 0 or paid >= total:
            counts['Paid'] += 1
        elif paid <= 0:
            counts['Unpaid'] += 1
        else:
            counts['Partially Paid'] += 1
    return counts


def build_dashboard(today=None):
    """A snapshot of the hospital right now (the notebook's `build_dashboard`)."""
    today = today or timezone.localdate()
    staff = User.objects.exclude(role=User.Role.PATIENT)
    appointments = Appointment.objects.all()
    open_cases = EmergencyCase.objects.filter(status__in=QUEUE_STATUSES)
    beds = Bed.objects.aggregate(
        occupied=Count('pk', filter=Q(status=Bed.Status.OCCUPIED)),
        available=Count('pk', filter=Q(status=Bed.Status.AVAILABLE)),
        maintenance=Count('pk', filter=Q(status=Bed.Status.MAINTENANCE)))
    invoiced = Invoice.objects.aggregate(total=Sum('total'))['total']
    received = Payment.objects.aggregate(total=Sum('amount'))['total']

    return {
        'patients': {'total': Patient.objects.count(), 'active': Patient.objects.filter(status=Patient.Status.ACTIVE).count()},
        'doctors': {'total': Doctor.objects.count(), 'active': Doctor.objects.filter(status=Doctor.Status.ACTIVE).count()},
        'staff': {'total': staff.count(), 'active': staff.filter(is_active=True).count()},
        'appointments': {
            'total': appointments.count(),
            'by_status': count_by(appointments, 'status', Appointment.Status.values),
            'today_by_status': count_by(appointments.filter(date=today), 'status', Appointment.Status.values),
        },
        'admissions': {
            'current': Admission.objects.filter(status=Admission.Status.ADMITTED).count(),
            'total': Admission.objects.count(),
            'occupied_beds': beds['occupied'],
            'available_beds': beds['available'],
            'maintenance_beds': beds['maintenance'],
        },
        'pharmacy': {
            'medicines': Medicine.objects.count(),
            'low_stock': Medicine.objects.filter(quantity__lt=LOW_STOCK_THRESHOLD).count(),
            'expired': Medicine.objects.filter(expiry_date__lt=today).count(),
            'expiring_soon': Medicine.objects.filter(
                expiry_date__gte=today, expiry_date__lte=today + timedelta(days=EXPIRY_WARNING_DAYS)).count(),
        },
        'billing': {
            'invoices': Invoice.objects.count(),
            'total_invoiced': cents(invoiced),
            'total_received': cents(received),                 # from payments, never from invoice totals
            'total_outstanding': cents(invoiced) - cents(received),
            'by_status': invoice_status_counts(),
        },
        'emergency': {
            'open_cases': open_cases.count(),
            'by_priority': count_by(open_cases, 'priority', EmergencyCase.Priority.values),
        },
    }


def make_report(date_range):
    """Counts and totals for a DateRange (the notebook's `make_report`). Both end dates are included."""
    start, end = date_range.start, date_range.end
    appointments = Appointment.objects.filter(date__range=(start, end))
    by_date = {str(row['date']): row['n'] for row in appointments.order_by('date').values('date').annotate(n=Count('pk'))}
    invoices = Invoice.objects.filter(date__range=(start, end))
    payments = Payment.objects.filter(date__range=(start, end))
    issues = StockMovement.objects.filter(kind=StockMovement.Kind.ISSUE, date__range=(start, end))

    return {
        'start': start,
        'end': end,
        'new_patients': Patient.objects.filter(registration_date__range=(start, end)).count(),
        'appointments': {
            'total': appointments.count(),
            'by_status': count_by(appointments, 'status', Appointment.Status.values),
            'by_date': by_date,
        },
        'admissions_started': Admission.objects.filter(admission_date__range=(start, end)).count(),
        'discharges': Admission.objects.filter(discharge_date__range=(start, end)).count(),
        'invoices': {'count': invoices.count(), 'total_invoiced': cents(invoices.aggregate(total=Sum('total'))['total'])},
        'payments': {'count': payments.count(), 'total_received': cents(payments.aggregate(total=Sum('amount'))['total'])},
        'medicine_issues': {'count': issues.count(), 'units': issues.aggregate(units=Sum('quantity'))['units'] or 0},
        # arrival_time is a date and time; __date compares the calendar day in the local time zone
        'emergency_cases': EmergencyCase.objects.filter(arrival_time__date__range=(start, end)).count(),
    }


def daily_report(day):
    return make_report(DateRange.day(day))


def monthly_report(month_text):
    return make_report(DateRange.month(month_text))
