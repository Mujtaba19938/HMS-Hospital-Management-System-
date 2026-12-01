"""The Reports page: one function per tab, each returning plain tables and key figures for a period.

The page and the CSV download both draw from `build_report`, so what you see is what you export.
Every table has raw values in `rows` (numbers stay numbers, for the CSV) and the same values written
for people in `shown` ("Rs 1,200", "45%"). Nothing here is stored; it is all counted from the records.
"""
from django.db.models import Count, Sum
from django.utils import timezone

from appointments.models import Appointment
from billing.models import Invoice, InvoiceItem, Payment
from core.constants import CURRENCY_LABEL
from emergency.models import QUEUE_STATUSES, EmergencyCase
from inpatient.models import Admission
from pharmacy.models import StockMovement

from ..formatting import money
from .ranges import cents
from .summary import count_by, make_report
from .widgets import alerts, bed_occupancy, busiest_hours, no_show_rate

TABS = [('summary', 'Summary'), ('appointments', 'Appointments'), ('admissions', 'Admissions'),
        ('pharmacy', 'Pharmacy'), ('billing', 'Billing'), ('emergency', 'Emergency')]
TAB_KEYS = [key for key, _ in TABS]
DISPLAY_LIMIT = 200          # rows drawn on the page for a long list; the CSV always has every row


def _show(value, kind):
    if value is None or value == '':
        return '—'
    if kind == 'money':
        return money(value)
    if kind == 'pct':
        return f'{value:.1f}%'
    if kind == 'int':
        return f'{value:,}'
    return str(value)


def _table(title, columns, rows):
    """columns: [(label, kind)], kind is text, int, money or pct. rows: lists of raw values."""
    rows = [list(row) for row in rows]
    kinds = [kind for _, kind in columns]
    return {
        'title': title, 'columns': [{'label': label, 'kind': kind} for label, kind in columns],
        'rows': rows,
        'shown': [[_show(value, kind) for value, kind in zip(row, kinds)] for row in rows[:DISPLAY_LIMIT]],
        'hidden_rows': max(0, len(rows) - DISPLAY_LIMIT),
    }


def _kpi(label, value, kind='int'):
    return {'label': label, 'value': value, 'text': _show(value, kind)}


def _share(count, total):
    return round(count / total * 100, 1) if total else 0.0


def _status_table(title, counts):
    total = sum(counts.values())
    return _table(title, [('Status', 'text'), ('Count', 'int'), ('Share', 'pct')],
                  [(status, n, _share(n, total)) for status, n in counts.items()])


# ------------------------------------------------------------------------------ tabs

def _summary(date_range, today):
    report = make_report(date_range)
    return {
        'kpis': [_kpi('New patients', report['new_patients']), _kpi('Appointments', report['appointments']['total']),
                 _kpi('Admissions started', report['admissions_started']), _kpi('Discharges', report['discharges']),
                 _kpi('Invoiced', report['invoices']['total_invoiced'], 'money'),
                 _kpi('Received', report['payments']['total_received'], 'money'),
                 _kpi('Medicine units issued', report['medicine_issues']['units']),
                 _kpi('Emergency cases', report['emergency_cases'])],
        'tables': [_status_table('Appointments by status', report['appointments']['by_status']),
                   _table('Money in the period', [('Item', 'text'), ('Count', 'int'), ('Amount', 'money')],
                          [('Invoices', report['invoices']['count'], report['invoices']['total_invoiced']),
                           ('Payments', report['payments']['count'], report['payments']['total_received'])])],
    }


def _appointments(date_range, today):
    span = (date_range.start, date_range.end)
    rows = Appointment.objects.filter(date__range=span)
    by_status = count_by(rows, 'status', Appointment.Status.values)
    rate, resolved = no_show_rate(date_range)
    by_day = [(str(r['date']), r['n']) for r in rows.order_by('date').values('date').annotate(n=Count('pk'))]
    doctors = {}
    for doctor_name, status in rows.order_by().values_list('doctor__name', 'status'):
        entry = doctors.setdefault(doctor_name, [0, 0])
        entry[0] += 1
        entry[1] += status == Appointment.Status.COMPLETED
    return {
        'kpis': [_kpi('Appointments', sum(by_status.values())), _kpi('Completed', by_status['Completed']),
                 _kpi('Cancelled', by_status['Cancelled']), _kpi('No-show', by_status['No-show']),
                 _kpi('No-show rate', rate, 'pct')],
        'tables': [_status_table('By status', by_status),
                   _table('By day', [('Date', 'text'), ('Appointments', 'int')], by_day),
                   _table('By doctor', [('Doctor', 'text'), ('Appointments', 'int'), ('Completed', 'int')],
                          sorted(((name, a, c) for name, (a, c) in doctors.items()), key=lambda r: (-r[1], r[0])))],
        'heatmap': busiest_hours(date_range),
        'notes': ['The no-show rate is no-shows out of appointments that were completed or missed.'] if resolved else [],
    }


def _admissions(date_range, today):
    span = (date_range.start, date_range.end)
    started = Admission.objects.filter(admission_date__range=span).select_related('patient', 'bed', 'doctor').order_by('admission_date', 'admission_id')
    beds = bed_occupancy()
    return {
        'kpis': [_kpi('Admissions started', started.count()),
                 _kpi('Discharges', Admission.objects.filter(discharge_date__range=span).count()),
                 _kpi('Admitted right now', Admission.objects.filter(status=Admission.Status.ADMITTED).count()),
                 _kpi('Bed occupancy now', beds['rate_pct'], 'pct')],
        'tables': [_table('Admissions that started in the period',
                          [('ID', 'text'), ('Patient', 'text'), ('Bed', 'text'), ('Doctor', 'text'), ('Admitted', 'text'),
                           ('Discharged', 'text'), ('Status', 'text'), ('Room days', 'int'), ('Room charge', 'money')],
                          [(a.admission_id, a.patient.name, a.bed.bed_id, a.doctor.name, str(a.admission_date),
                            str(a.discharge_date or ''), a.status, a.room_days, a.room_charge) for a in started]),
                   _table('Beds right now', [('Status', 'text'), ('Beds', 'int')],
                          [('Occupied', beds['occupied']), ('Available', beds['available']), ('Under maintenance', beds['maintenance'])])],
    }


def _pharmacy(date_range, today):
    issues = StockMovement.objects.filter(kind=StockMovement.Kind.ISSUE, date__range=(date_range.start, date_range.end))
    per_medicine = issues.order_by().values('medicine__name').annotate(n=Count('pk'), units=Sum('quantity')).order_by('-units', 'medicine__name')
    alert_data = alerts(today)
    stock = ([(m['name'], m['quantity'], str(m['expiry_date']), 'Low stock') for m in alert_data['low_stock']]
             + [(m['name'], m['quantity'], str(m['expiry_date']), 'Expired') for m in alert_data['expired']]
             + [(m['name'], m['quantity'], str(m['expiry_date']), 'Expires within 30 days') for m in alert_data['expiring_soon']])
    return {
        'kpis': [_kpi('Issues', issues.count()), _kpi('Units issued', issues.aggregate(u=Sum('quantity'))['u'] or 0),
                 _kpi('Low stock now', len(alert_data['low_stock'])), _kpi('Expired now', len(alert_data['expired'])),
                 _kpi('Expiring soon', len(alert_data['expiring_soon']))],
        'tables': [_table('Medicines issued in the period', [('Medicine', 'text'), ('Issues', 'int'), ('Units', 'int')],
                          [(r['medicine__name'], r['n'], r['units']) for r in per_medicine]),
                   _table('Stock needing attention (as of today)', [('Medicine', 'text'), ('Quantity', 'int'), ('Expiry date', 'text'), ('Why', 'text')], stock)],
        'notes': ['Stock needing attention is a snapshot of today, not of the chosen period.'],
    }


def _billing(date_range, today):
    span = (date_range.start, date_range.end)
    invoices = Invoice.objects.filter(date__range=span)
    payments = Payment.objects.filter(date__range=span)
    invoiced = cents(invoices.aggregate(t=Sum('total'))['t'])
    received = cents(payments.aggregate(t=Sum('amount'))['t'])
    mix = {kind: cents(0) for kind in InvoiceItem.ChargeType.values}
    for row in InvoiceItem.objects.filter(invoice__date__range=span).order_by().values('charge_type').annotate(a=Sum('amount')):
        mix[row['charge_type']] = cents(row['a'])
    mix_total = sum(mix.values())
    methods = payments.order_by().values('method').annotate(n=Count('pk'), a=Sum('amount')).order_by('method')
    listed = invoices.annotate(paid_sum=Sum('payments__amount')).select_related('patient').order_by('date', 'invoice_id')
    rows = []
    for inv in listed:
        paid = cents(inv.paid_sum)
        rows.append((inv.invoice_id, str(inv.date), inv.patient.name, inv.total, paid, inv.total - paid,
                     'Paid' if paid >= inv.total else ('Unpaid' if paid <= 0 else 'Partially Paid')))
    return {
        'kpis': [_kpi('Invoiced', invoiced, 'money'), _kpi('Received', received, 'money'),
                 _kpi('Invoices', invoices.count()), _kpi('Payments', payments.count())],
        'tables': [_table('Charges by type', [('Type', 'text'), ('Amount', 'money'), ('Share', 'pct')],
                          [(kind, amount, _share(float(amount), float(mix_total))) for kind, amount in mix.items()]),
                   _table('Payments by method', [('Method', 'text'), ('Payments', 'int'), ('Amount', 'money')],
                          [(r['method'], r['n'], cents(r['a'])) for r in methods]),
                   _table('Invoices in the period', [('Invoice', 'text'), ('Date', 'text'), ('Patient', 'text'), ('Total', 'money'),
                                                    ('Paid (all time)', 'money'), ('Still owed', 'money'), ('Status', 'text')], rows)],
        'notes': ['Received is money paid inside the period, whichever invoice it was for; "Paid (all time)" counts every payment on an invoice.'],
    }


def _emergency(date_range, today):
    cases = EmergencyCase.objects.filter(arrival_time__date__range=(date_range.start, date_range.end)).select_related('doctor').order_by('arrival_time')
    by_priority = count_by(cases, 'priority', EmergencyCase.Priority.values)
    by_status = count_by(cases, 'status', EmergencyCase.Status.values)
    return {
        'kpis': [_kpi('Cases', cases.count()), _kpi('Critical', by_priority.get('Critical', 0)),
                 _kpi('Still open', cases.filter(status__in=QUEUE_STATUSES).count())],
        'tables': [_status_table('By priority', by_priority), _status_table('By status', by_status),
                   _table('Cases in the period', [('Case', 'text'), ('Arrived', 'text'), ('Patient', 'text'), ('Reason', 'text'),
                                                  ('Priority', 'text'), ('Status', 'text'), ('Doctor', 'text')],
                          [(c.case_id, timezone.localtime(c.arrival_time).strftime('%Y-%m-%d %H:%M'), c.patient_name, c.reason,
                            c.priority, c.status, c.doctor.name if c.doctor else '') for c in cases])],
    }


BUILDERS = {'summary': _summary, 'appointments': _appointments, 'admissions': _admissions,
            'pharmacy': _pharmacy, 'billing': _billing, 'emergency': _emergency}


def build_report(tab, date_range, today=None):
    """Key figures and tables for one tab. `tab` must be one of TAB_KEYS."""
    if tab not in BUILDERS:
        raise KeyError(tab)
    today = today or timezone.localdate()
    data = BUILDERS[tab](date_range, today)
    data.setdefault('notes', [])
    return {'tab': tab, 'title': dict(TABS)[tab], 'start': date_range.start, 'end': date_range.end, **data}


# ------------------------------------------------------------------------------- CSV

def _safe(value):
    """A spreadsheet runs a cell that starts with = + - or @ as a formula. Put a quote in front of text that does."""
    if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + value
    return value


def csv_rows(report):
    """Every row of a report as lists, ready for csv.writer: a title block, the key figures, then each table."""
    out = [[f'HMS report: {report["title"]}'], ['From', str(report['start'])], ['To', str(report['end'])],
           [f'Money is written as plain numbers in {CURRENCY_LABEL}.'], []]
    if report['kpis']:
        out.append(['Key figures'])
        out += [[k['label'], '' if k['value'] is None else k['value']] for k in report['kpis']]
        out.append([])
    for table in report['tables']:
        out.append([table['title']])
        out.append([c['label'] for c in table['columns']])
        out += [[_safe(v) for v in row] for row in table['rows']]
        out.append([])
    return out
