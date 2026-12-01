"""Billing page. The notebook's roles: Admin and Receptionist create invoices, record payments and view invoices;
only Admin may authorize a discount. Everyone else gets a 403 page."""
from decimal import Decimal
from urllib.parse import quote

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce, Round
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import User
from accounts.permissions import role_required
from patients.models import Patient

from . import services
from .forms import ChargeFormSet, InvoiceOptionsForm, PatientLookupForm, PaymentForm
from .models import Invoice

Role = User.Role
STAFF = (Role.ADMIN, Role.RECEPTIONIST)
PAGE_SIZE = 25
STATUSES = ['Unpaid', 'Partially Paid', 'Paid']


def invoices_with_paid():
    """Invoices with `paid_sum` worked out in the database (rounded to cents, as the notebook's rule needs)."""
    return Invoice.objects.select_related('patient').annotate(
        paid_sum=Round(Coalesce(Sum('payments__amount'), Value(Decimal('0')), output_field=DecimalField()), 2))


def status_filter(status):
    from django.db.models import F
    if status == 'Paid':
        return Q(total=0) | Q(paid_sum__gte=F('total'))
    if status == 'Unpaid':
        return Q(total__gt=0, paid_sum__lte=0)
    return Q(total__gt=0, paid_sum__gt=0, paid_sum__lt=F('total'))


def status_of(total, paid):
    if total == 0 or paid >= total:
        return 'Paid'
    return 'Unpaid' if paid <= 0 else 'Partially Paid'


@role_required(*STAFF)
def invoice_list(request):
    status = request.GET.get('status', '')
    if status not in STATUSES:
        status = ''
    text = request.GET.get('q', '').strip()[:60]
    rows = invoices_with_paid()
    if status:
        rows = rows.filter(status_filter(status))
    if text:
        rows = rows.filter(Q(invoice_id__iexact=text) | Q(patient__patient_id__iexact=text) | Q(patient__name__icontains=text))
    page = Paginator(rows.order_by('-date', '-invoice_id'), PAGE_SIZE).get_page(request.GET.get('page'))
    for invoice in page.object_list:
        invoice.balance_due = invoice.total - invoice.paid_sum
        invoice.state = status_of(invoice.total, invoice.paid_sum)
    keep = '&'.join(f'{k}={quote(v)}' for k, v in (('q', text), ('status', status)) if v)
    return render(request, 'billing/list.html', {'page': page, 'q': text, 'status': status, 'statuses': STATUSES, 'keep': keep})


@role_required(*STAFF)
def invoice_detail(request, invoice_id, payment_form=None):
    invoice = get_object_or_404(invoices_with_paid().prefetch_related('items'), invoice_id__iexact=invoice_id)
    payments = invoice.payments.select_related('recorded_by').order_by('date', 'payment_id')
    balance = invoice.total - invoice.paid_sum
    return render(request, 'billing/detail.html', {
        'inv': invoice, 'items': invoice.items.all(), 'payments': payments, 'balance': balance,
        'state': status_of(invoice.total, invoice.paid_sum), 'form': payment_form or PaymentForm(),
    })


@role_required(*STAFF)
def invoice_new(request):
    is_admin = request.user.role == Role.ADMIN
    code = request.GET.get('patient', '').strip()
    patient = Patient.objects.filter(patient_id__iexact=code).first() if code else None

    if patient is None:
        lookup = PatientLookupForm(request.GET) if code else PatientLookupForm()
        if code:
            lookup.is_valid()
        return render(request, 'billing/new_lookup.html', {'form': lookup})

    auto = services.unbilled_charges(patient)
    formset = ChargeFormSet(request.POST or None, prefix='line')
    options = InvoiceOptionsForm(request.POST or None, is_admin=is_admin)
    if request.method == 'POST' and formset.is_valid() and options.is_valid():
        lines = [line for form in formset if (line := form.line())]
        try:
            invoice = services.create_invoice(patient, lines, options.cleaned_data.get('discount') or 0, options.cleaned_data['include_auto'], request.user)
        except services.BillingError as error:
            options.add_error(None, str(error))
        else:
            messages.success(request, f'Invoice {invoice.invoice_id} created for {patient.name}: subtotal Rs {invoice.subtotal:,.2f}, '
                                      f'discount Rs {invoice.discount:,.2f}, total Rs {invoice.total:,.2f}.')
            return redirect('billing:invoice-detail', invoice_id=invoice.invoice_id)
    return render(request, 'billing/new.html', {
        'patient': patient, 'auto': auto, 'auto_total': sum((c['amount'] for c in auto), Decimal('0')), 'formset': formset, 'options': options,
        'errors': bool(request.method == 'POST' and (formset.errors and any(formset.errors) or options.errors)),
    })


@role_required(*STAFF)
def payment_new(request, invoice_id):
    if request.method != 'POST':
        return redirect('billing:invoice-detail', invoice_id=invoice_id)
    invoice = get_object_or_404(Invoice, invoice_id__iexact=invoice_id)
    form = PaymentForm(request.POST)
    if form.is_valid():
        try:
            payment = services.record_payment(invoice, form.cleaned_data['amount'], form.cleaned_data['method'], form.cleaned_data['date'], request.user)
        except services.BillingError as error:
            form.add_error(None, str(error))
        else:
            invoice = invoices_with_paid().get(pk=invoice.pk)
            messages.success(request, f'Payment {payment.payment_id} of Rs {payment.amount:,.2f} recorded. Outstanding Rs {invoice.total - invoice.paid_sum:,.2f} '
                                      f'({status_of(invoice.total, invoice.paid_sum)}).')
            return redirect('billing:invoice-detail', invoice_id=invoice.invoice_id)
    return invoice_detail(request, invoice_id, payment_form=form)
