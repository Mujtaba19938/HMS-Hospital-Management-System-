"""Billing rules, ported from the notebook's section 11. Functions raise `BillingError` with a message that can be
shown to the person; a failed step saves nothing.

* Automatic charges for a patient: the doctor's fee for each Completed appointment, the room charge for each
  Discharged admission, and each medicine issued against that patient's prescription. Every charge remembers its
  `source`, so it can be billed only once (the database enforces this too).
* Subtotal - discount = total. Only an Admin may authorize a discount, at most 20% of the subtotal.
* A payment must be above zero and no more than the balance; its date cannot be before the invoice date. The
  invoice total never changes when a payment is made; paid, balance and status are always worked out from payments.
"""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment
from clinical.models import Prescription
from core.constants import MAX_DISCOUNT_PERCENT
from inpatient.models import Admission
from pharmacy.models import StockMovement

from .models import Invoice, InvoiceItem, Payment

CENT = Decimal('0.01')


class BillingError(Exception):
    pass


def money(value):
    return Decimal(value).quantize(CENT)


def unbilled_charges(patient):
    """Charges from other modules for this patient that are not on any invoice yet, as plain dictionaries."""
    billed = set(InvoiceItem.objects.exclude(source='').values_list('source', flat=True))
    found = []

    for a in Appointment.objects.filter(patient=patient, status=Appointment.Status.COMPLETED).select_related('doctor').order_by('date', 'slot'):
        source = f'appointment:{a.appointment_id}'
        if source not in billed:
            found.append({'charge_type': 'Consultation', 'description': f'Consultation with {a.doctor.name} on {a.date}',
                          'quantity': 1, 'unit_price': money(a.doctor.fee), 'source': source})

    for ad in Admission.objects.filter(patient=patient, status=Admission.Status.DISCHARGED).order_by('admission_date'):
        source = f'admission:{ad.admission_id}'
        if source not in billed:
            found.append({'charge_type': 'Room', 'description': f'Room, bed {ad.bed.bed_id} ({ad.admission_date} to {ad.discharge_date})',
                          'quantity': ad.room_days, 'unit_price': money(ad.daily_rate), 'source': source})

    prescription_ids = {rx.prescription_id for rx in Prescription.objects.filter(record__patient=patient)}
    if prescription_ids:
        issues = StockMovement.objects.filter(kind=StockMovement.Kind.ISSUE, reference__contains='#').select_related('medicine').order_by('movement_id')
        for m in issues:
            source = f'movement:{m.movement_id}'
            if source not in billed and m.reference.split('#')[0] in prescription_ids:
                found.append({'charge_type': 'Medicine', 'description': m.medicine.name, 'quantity': m.quantity,
                              'unit_price': money(m.unit_price), 'source': source})
    for item in found:
        item['amount'] = money(item['quantity'] * item['unit_price'])
    return found


def discount_limit(subtotal):
    return money(subtotal * MAX_DISCOUNT_PERCENT / 100)


def create_invoice(patient, manual_items, discount, include_auto, user):
    """manual_items: dicts with charge_type, description, quantity, unit_price (already validated for type)."""
    discount = money(discount or 0)
    if discount < 0:
        raise BillingError('Discount cannot be negative.')
    if discount > 0 and getattr(user, 'role', None) != User.Role.ADMIN:
        raise BillingError('Only an Admin can authorize a discount.')

    items = list(unbilled_charges(patient)) if include_auto else []
    for raw in manual_items:
        items.append({**raw, 'unit_price': money(raw['unit_price']), 'amount': money(raw['quantity'] * money(raw['unit_price'])), 'source': ''})
    if not items:
        raise BillingError('There are no charges to invoice.')

    subtotal = money(sum(item['amount'] for item in items))
    if discount > subtotal:
        raise BillingError('Discount cannot exceed the invoice subtotal.')
    limit = discount_limit(subtotal)
    if discount > limit:
        raise BillingError(f'Discount cannot exceed {MAX_DISCOUNT_PERCENT}% of the subtotal (Rs {limit:,.2f}).')

    try:
        with transaction.atomic():
            invoice = Invoice.objects.create(patient=patient, date=timezone.localdate(), subtotal=subtotal, discount=discount,
                                             total=subtotal - discount)
            InvoiceItem.objects.bulk_create([InvoiceItem(invoice=invoice, **item) for item in items])
    except IntegrityError:
        raise BillingError('One of these charges was just put on another invoice. Please reload and try again.') from None
    return invoice


def paid_amount(invoice):
    return money(invoice.payments.aggregate(t=Sum('amount'))['t'] or 0)


def record_payment(invoice, amount, method, day, user):
    amount = money(amount)
    if amount <= 0:
        raise BillingError('Payment must be greater than zero.')
    with transaction.atomic():
        invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)       # two people cannot overpay together
        balance = invoice.total - paid_amount(invoice)
        if balance <= 0:
            raise BillingError('This invoice is already fully paid.')
        if amount > balance:
            raise BillingError(f'Payment cannot exceed the outstanding balance (Rs {balance:,.2f}).')
        if day < invoice.date:
            raise BillingError('Payment date cannot be before the invoice date.')
        payment = Payment.objects.create(invoice=invoice, amount=amount, method=method, date=day,
                                         recorded_by=user if getattr(user, 'is_authenticated', False) else None)
    return payment
