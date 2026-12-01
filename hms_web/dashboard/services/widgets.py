"""Calculations behind each Overview card. Every function returns plain numbers and dictionaries,
so the views (phase 5) only have to draw them. Nothing here is stored: it is all counted from the records.
"""
from bisect import bisect_right
from datetime import timedelta

from django.db.models import Count, Min, Q, Sum
from django.db.models.functions import ExtractHour, ExtractIsoWeekDay
from django.utils import timezone

from appointments.models import Appointment
from billing.models import Invoice, InvoiceItem, Payment
from clinical.models import VisitRecord
from core.constants import CURRENCY_LABEL, EXPIRY_WARNING_DAYS, LOW_STOCK_THRESHOLD, WEEKDAYS
from emergency.models import QUEUE_STATUSES, EmergencyCase
from inpatient.models import Bed
from patients.models import Patient
from pharmacy.models import Medicine

from .ranges import DateRange, add_months, align_buckets, bucket_label, cents, change, effective_granularity, make_buckets
from .summary import count_by, invoice_status_counts


# ------------------------------------------------------------------ appointment funnel

def appointment_funnel(date_range):
    """The patient journey for the appointments in the range, with the conversion and drop-off at each step:

        Booked -> Showed up -> Visit recorded -> Billed -> Paid in full

    Each step is a subset of the one before it, so the numbers can only go down.
      * Showed up       = Checked-in + Completed.
      * Visit recorded  = completed appointments that have a Completed visit record.
      * Billed          = of those, the ones whose consultation charge is on an invoice.
      * Paid in full    = of those, the ones whose invoice is fully paid.
    People who cancelled, did not show or are still booked are the drop-off after the first step (see `outcomes`).
    """
    appointments = Appointment.objects.filter(date__range=(date_range.start, date_range.end))
    counts = count_by(appointments, 'status', Appointment.Status.values)

    recorded = set(appointments.filter(status=Appointment.Status.COMPLETED, visit_record__status=VisitRecord.Status.COMPLETED)
                   .values_list('appointment_id', flat=True))
    consultation_invoice = {
        source.split(':', 1)[1]: invoice_id
        for source, invoice_id in InvoiceItem.objects.filter(source__startswith='appointment:').values_list('source', 'invoice_id')}
    billed = {code for code in recorded if code in consultation_invoice}
    fully_paid = {pk for pk, total, paid in Invoice.objects.order_by().annotate(paid_sum=Sum('payments__amount')).values_list('pk', 'total', 'paid_sum')
                  if total == 0 or cents(paid) >= total}
    paid = {code for code in billed if consultation_invoice[code] in fully_paid}

    steps = [
        ('booked', 'Booked', sum(counts.values())),
        ('showed_up', 'Showed up', counts['Checked-in'] + counts['Completed']),
        ('visit_recorded', 'Visit recorded', len(recorded)),
        ('billed', 'Billed', len(billed)),
        ('paid', 'Paid in full', len(paid)),
    ]
    stages, previous = [], None
    for key, label, count in steps:
        conversion = None if previous in (None, 0) else round(count / previous * 100, 1)
        stages.append({'key': key, 'label': label, 'count': count, 'conversion': conversion,
                       'drop_off': None if conversion is None else round(conversion - 100, 1)})
        previous = count
    return {
        'stages': stages,
        'outcomes': {'cancelled': counts['Cancelled'], 'no_show': counts['No-show'], 'still_booked': counts['Booked']},
        'by_status': counts,
    }


# ------------------------------------------------------------------- weekday dot-matrix

def _weekday_counts(model, field, date_range, extra=Q()):
    queryset = model.objects.filter(extra, **{f'{field}__range': (date_range.start, date_range.end)})
    counts = {day: 0 for day in WEEKDAYS}
    for row in queryset.order_by().annotate(weekday=ExtractIsoWeekDay(field)).values('weekday').annotate(n=Count('pk')):
        counts[WEEKDAYS[row['weekday'] - 1]] = row['n']
    return counts


def _weekday_block(model, field, date_range, extra=Q(), compare=None):
    current = _weekday_counts(model, field, date_range, extra)
    previous = _weekday_counts(model, field, compare or date_range.previous(), extra)
    total, previous_total = sum(current.values()), sum(previous.values())
    # On a tie the earliest weekday of the week wins, so the answer never depends on database order.
    peak = max(WEEKDAYS, key=lambda day: (current[day], -WEEKDAYS.index(day))) if total else None
    return {'counts': current, 'total': total, 'peak': peak, 'previous_total': previous_total,
            'change': change(total, previous_total)}


def appointments_by_weekday(date_range, compare=None):
    """How busy each weekday is. Cancelled appointments do not make a day busier, so they are left out.
    `compare` is the period to compare with (the period before, if not given)."""
    return _weekday_block(Appointment, 'date', date_range, ~Q(status=Appointment.Status.CANCELLED), compare)


def new_patients_by_weekday(date_range, compare=None):
    return _weekday_block(Patient, 'registration_date', date_range, compare=compare)


# ------------------------------------------------------------------------------ billing

def billing_summary(date_range, compare=None):
    """Invoiced and received in the range, the charge mix, and what is still unpaid overall.

    `received` is counted from payments made in the range (any invoice), never from invoice totals.
    `compare` is the period to compare with (the period before, if not given).
    """
    def invoiced(day_range):
        return cents(Invoice.objects.filter(date__range=(day_range.start, day_range.end)).aggregate(t=Sum('total'))['t'])

    def received(day_range):
        return cents(Payment.objects.filter(date__range=(day_range.start, day_range.end)).aggregate(t=Sum('amount'))['t'])

    previous = compare or date_range.previous()
    mix = {kind: cents(0) for kind in InvoiceItem.ChargeType.values}
    items = InvoiceItem.objects.filter(invoice__date__range=(date_range.start, date_range.end))
    for row in items.order_by().values('charge_type').annotate(amount=Sum('amount')):
        mix[row['charge_type']] = cents(row['amount'])
    mix_total = sum(mix.values())

    status_counts = invoice_status_counts()
    all_invoiced = cents(Invoice.objects.aggregate(t=Sum('total'))['t'])
    all_received = cents(Payment.objects.aggregate(t=Sum('amount'))['t'])
    return {
        'invoiced': invoiced(date_range),
        'invoiced_change': change(invoiced(date_range), invoiced(previous)),
        'received': received(date_range),
        'received_change': change(received(date_range), received(previous)),
        'by_type': [{'type': kind, 'amount': amount,
                     'share_pct': round(float(amount / mix_total * 100), 1) if mix_total else 0.0}
                    for kind, amount in mix.items()],
        'outstanding': all_invoiced - all_received,
        'open_invoices': status_counts['Unpaid'] + status_counts['Partially Paid'],
    }


# ---------------------------------------------------------------- return-patient rate

def _period_title(bucket, granularity):
    start, end = bucket.start, bucket.end
    if granularity == 'daily':
        return f'{start:%b} {start.day}, {start.year}'
    if granularity == 'monthly' and start.day == 1 and (end + timedelta(days=1)).day == 1:
        return f'{start:%B %Y}'
    return f'{start:%b} {start.day} – {end:%b} {end.day}, {end.year}'


def _return_rate_rows(buckets, granularity):
    """For each piece: of the patients who completed a visit in it, how many had a completed visit before it."""
    completed = Appointment.objects.filter(status=Appointment.Status.COMPLETED).order_by()
    first_visit = dict(completed.values('patient_id').annotate(first=Min('date')).values_list('patient_id', 'first'))
    starts = [bucket.start for bucket in buckets]
    seen = [set() for _ in buckets]
    window = completed.filter(date__range=(buckets[0].start, buckets[-1].end)).values_list('patient_id', 'date')
    for patient_id, day in window:
        seen[bisect_right(starts, day) - 1].add(patient_id)

    rows = []
    for bucket, patients in zip(buckets, seen):
        returning = {patient for patient in patients if first_visit[patient] < bucket.start}
        rows.append({
            'period': bucket.start.isoformat(), 'label': bucket_label(bucket, granularity), 'title': _period_title(bucket, granularity),
            'patients_seen': len(patients), 'returning': len(returning),
            'rate_pct': round(len(returning) / len(patients) * 100, 1) if patients else 0.0,
        })
    return rows


def return_patient_rate(months=6, today=None):
    """For each of the last `months` months: of the patients who completed a visit, how many had been seen before.

    This is the hospital's version of a retention curve. The current month is included (so far).
    """
    today = today or timezone.localdate()
    window = DateRange(add_months(today.replace(day=1), -(months - 1)), today)
    return _return_rate_rows(make_buckets(window, 'monthly'), 'monthly')


RETURN_RATE_WINDOW_DAYS = {'daily': 30, 'weekly': 84}      # monthly always shows the last six months


def return_rate_series(end, granularity='monthly'):
    """The returning-patient rate for the last 30 days (daily), 12 weeks (weekly) or 6 months (monthly) up to `end`."""
    if granularity == 'monthly':
        return return_patient_rate(6, end)
    days = RETURN_RATE_WINDOW_DAYS[granularity]
    return _return_rate_rows(make_buckets(DateRange(end - timedelta(days=days - 1), end), granularity), granularity)


# ------------------------------------------------------------------- activity over time

def _daily_totals(date_range):
    """Completed visits and money received on each day of the period: ({day: count}, {day: Decimal})."""
    span = (date_range.start, date_range.end)
    visits = {row['date']: row['n'] for row in
              Appointment.objects.filter(status=Appointment.Status.COMPLETED, date__range=span).order_by().values('date').annotate(n=Count('pk'))}
    revenue = {row['date']: cents(row['total']) for row in
               Payment.objects.filter(date__range=span).order_by().values('date').annotate(total=Sum('amount'))}
    return visits, revenue


def activity_series(date_range, granularity='daily', compare=None):
    """Completed visits and money received per day, week or month, next to the compared period.

    Weeks are blocks of 7 days from the start of the period; months are calendar months cut to the period.
    A very long period is shown with coarser pieces (see `coarsened`), so there are never too many bars.
    Every piece of the chosen period is matched with the piece of the compared period at the same place."""
    compare = compare or date_range.previous()
    used = effective_granularity(date_range, granularity)
    buckets = make_buckets(date_range, used)
    matches = align_buckets(buckets, date_range.start, compare)
    visits, revenue = _daily_totals(date_range)
    compare_visits, compare_revenue = _daily_totals(compare)

    def days(piece):
        return [piece.start + timedelta(days=offset) for offset in range(piece.days)]

    rows = []
    for bucket, match in zip(buckets, matches):
        rows.append({
            'start': bucket.start.isoformat(), 'end': bucket.end.isoformat(),
            'label': bucket_label(bucket, used, date_range.end.year), 'title': _period_title(bucket, used),
            'visits': sum(visits.get(day, 0) for day in days(bucket)),
            'revenue': cents(sum((revenue.get(day, 0) for day in days(bucket)), 0)),
            'visits_compare': None if match is None else sum(compare_visits.get(day, 0) for day in days(match)),
            'revenue_compare': None if match is None else cents(sum((compare_revenue.get(day, 0) for day in days(match)), 0)),
        })
    totals = {
        'visits': sum(visits.values()), 'visits_compare': sum(compare_visits.values()),
        'revenue': cents(sum(revenue.values(), 0)), 'revenue_compare': cents(sum(compare_revenue.values(), 0)),
    }
    totals['visits_change'] = change(totals['visits'], totals['visits_compare'])
    totals['revenue_change'] = change(totals['revenue'], totals['revenue_compare'])
    return {'granularity': used, 'requested': granularity, 'coarsened': used != granularity, 'buckets': rows, 'totals': totals}


# --------------------------------------------------------------------------- heatmap

def busiest_hours(date_range):
    """Appointments by hour of the day and weekday (cancelled ones left out), for the heatmap."""
    queryset = (Appointment.objects.filter(date__range=(date_range.start, date_range.end))
                .exclude(status=Appointment.Status.CANCELLED).order_by()
                .annotate(weekday=ExtractIsoWeekDay('date'), hour=ExtractHour('slot'))
                .values('weekday', 'hour').annotate(n=Count('pk')))
    cells = {(row['hour'], WEEKDAYS[row['weekday'] - 1]): row['n'] for row in queryset}
    hours = list(range(min(h for h, _ in cells), max(h for h, _ in cells) + 1)) if cells else []
    return {
        'weekdays': WEEKDAYS,
        'hours': hours,
        'matrix': {hour: {day: cells.get((hour, day), 0) for day in WEEKDAYS} for hour in hours},
        'max': max(cells.values()) if cells else 0,
    }


# --------------------------------------------------------------------------- beds

def bed_occupancy():
    counts = Bed.objects.aggregate(
        occupied=Count('pk', filter=Q(status=Bed.Status.OCCUPIED)),
        available=Count('pk', filter=Q(status=Bed.Status.AVAILABLE)),
        maintenance=Count('pk', filter=Q(status=Bed.Status.MAINTENANCE)))
    usable = counts['occupied'] + counts['available']          # a bed under maintenance cannot be used
    return {**counts, 'total': usable + counts['maintenance'], 'usable': usable,
            'rate_pct': round(counts['occupied'] / usable * 100, 1) if usable else None}


# ----------------------------------------------------------------------- alerts bell

def alerts(today=None):
    today = today or timezone.localdate()
    low = Medicine.objects.filter(quantity__lt=LOW_STOCK_THRESHOLD).order_by('quantity', 'medicine_id')
    expired = Medicine.objects.filter(expiry_date__lt=today).order_by('expiry_date', 'medicine_id')
    soon = Medicine.objects.filter(expiry_date__gte=today, expiry_date__lte=today + timedelta(days=EXPIRY_WARNING_DAYS)).order_by('expiry_date', 'medicine_id')
    open_cases = EmergencyCase.objects.filter(status__in=QUEUE_STATUSES)

    def rows(queryset):
        return [{'medicine_id': m.medicine_id, 'name': m.name, 'quantity': m.quantity, 'expiry_date': m.expiry_date} for m in queryset]

    return {
        'low_stock': rows(low), 'expired': rows(expired), 'expiring_soon': rows(soon),
        'open_emergency': open_cases.count(),
        'critical_emergency': open_cases.filter(priority=EmergencyCase.Priority.CRITICAL).count(),
    }


# --------------------------------------------------------------------------- insights

def no_show_rate(date_range):
    """No-shows as a share of appointments that were resolved (completed or missed). None if there are none."""
    counts = count_by(Appointment.objects.filter(date__range=(date_range.start, date_range.end)), 'status', Appointment.Status.values)
    resolved = counts['Completed'] + counts['No-show']
    return (counts['No-show'] / resolved * 100 if resolved else None), resolved


def _names(rows, limit=3):
    names = [row['name'] for row in rows[:limit]]
    return ', '.join(names) + (f' and {len(rows) - limit} more' if len(rows) > limit else '')


def insights(date_range, today=None, minimum_appointments=5, alert_data=None, billing=None, beds=None,
             compare=None, compare_name='the previous period'):
    """Plain, rule-based observations for the Insights card. Each has a stable `key` and a `tone`
    (positive, neutral or warning). Only rules that apply right now are returned; none is invented.

    A page that has already worked out the alerts, billing summary or bed occupancy can pass them in
    (alert_data, billing, beds) so nothing is counted twice. `compare` is the period the no-show rate is
    compared with (the period before, if not given); `compare_name` is how the text refers to it."""
    today = today or timezone.localdate()
    found = []
    alert = alert_data if alert_data is not None else alerts(today)

    if alert['open_emergency']:
        critical = alert['critical_emergency']
        found.append({'key': 'emergency', 'tone': 'warning' if critical else 'neutral', 'value': alert['open_emergency'],
                      'headline': str(alert['open_emergency']),
                      'text': f"open emergency cases, {critical} critical."})
    if alert['low_stock']:
        found.append({'key': 'low_stock', 'tone': 'warning', 'value': len(alert['low_stock']),
                      'headline': str(len(alert['low_stock'])),
                      'text': f"medicines are low on stock: {_names(alert['low_stock'])}."})
    if alert['expired'] or alert['expiring_soon']:
        found.append({'key': 'expiry', 'tone': 'warning', 'value': len(alert['expired']) + len(alert['expiring_soon']),
                      'headline': str(len(alert['expired']) + len(alert['expiring_soon'])),
                      'text': f"medicines expired ({len(alert['expired'])}) or expire within {EXPIRY_WARNING_DAYS} days ({len(alert['expiring_soon'])})."})

    current, current_resolved = no_show_rate(date_range)
    previous, previous_resolved = no_show_rate(compare or date_range.previous())
    if (current is not None and previous is not None
            and current_resolved >= minimum_appointments and previous_resolved >= minimum_appointments):
        difference = round(current - previous, 1)
        if abs(difference) < 0.5:
            tone, movement = 'neutral', 'was unchanged'
        elif difference < 0:
            tone, movement = 'positive', f'fell by {abs(difference):.0f} points'
        else:
            tone, movement = 'warning', f'rose by {difference:.0f} points'
        found.append({'key': 'no_show', 'tone': tone, 'value': difference, 'headline': f'{current:.0f}%',
                      'text': f'No-show rate {movement} compared with {compare_name}.'})

    beds = beds if beds is not None else bed_occupancy()
    if beds['rate_pct'] is not None:
        found.append({'key': 'bed_occupancy', 'tone': 'warning' if beds['rate_pct'] >= 90 else 'neutral',
                      'value': beds['rate_pct'], 'headline': f"{beds['rate_pct']:.0f}%",
                      'text': f"bed occupancy: {beds['occupied']} of {beds['usable']} usable beds are in use."})

    billing = billing if billing is not None else billing_summary(date_range)
    if billing['outstanding'] > 0:
        found.append({'key': 'outstanding', 'tone': 'neutral', 'value': billing['outstanding'],
                      'headline': f"{CURRENCY_LABEL} {billing['outstanding']:,.0f}",
                      'text': f"is still unpaid across {billing['open_invoices']} invoices."})
    return found
