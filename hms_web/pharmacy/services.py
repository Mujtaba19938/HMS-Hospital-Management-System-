"""Pharmacy rules, ported from the notebook's section 10. Functions raise `PharmacyError` with a message that can
be shown to the person; a failed step saves nothing.

* Quantity changes ONLY through stock-in and issue, and every change leaves a movement (opening stock, stock in or
  issue) with the balance afterwards and the unit price at that time, so billing can use it.
* Issue: the quantity must be positive and no more than the stock on hand; an expired medicine (expiry date before
  today) cannot be issued.
* Against a prescription line: the visit record must be Completed and each line can be dispensed only once.
  Without one it is an authorized SALE.
* Low stock: quantity below 10. Soon to expire: not expired yet, expiring within 30 days.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from clinical.models import Prescription, VisitRecord
from core.constants import EXPIRY_WARNING_DAYS, LOW_STOCK_THRESHOLD

from .models import Medicine, StockMovement


class PharmacyError(Exception):
    pass


def is_expired(medicine, today=None):
    return medicine.expiry_date < (today or timezone.localdate())


def alert_filters(today=None):
    """The three alert lists as ready-made Q objects (the same rules the dashboard uses)."""
    today = today or timezone.localdate()
    return {
        'low': Q(quantity__lt=LOW_STOCK_THRESHOLD),
        'expired': Q(expiry_date__lt=today),
        'soon': Q(expiry_date__gte=today, expiry_date__lte=today + timedelta(days=EXPIRY_WARNING_DAYS)),
    }


def _movement(medicine, kind, quantity, reference, user):
    return StockMovement.objects.create(
        medicine=medicine, kind=kind, quantity=quantity, balance_after=medicine.quantity, unit_price=medicine.price,
        date=timezone.localdate(), reference=reference, performed_by=user if getattr(user, 'is_authenticated', False) else None)


def create_medicine(form_data, user):
    """Saves a new medicine (from a validated form) and, if it has stock, its opening-stock movement."""
    with transaction.atomic():
        medicine = Medicine.objects.create(**form_data)
        if medicine.quantity > 0:
            _movement(medicine, StockMovement.Kind.OPENING, medicine.quantity, 'Initial stock', user)
    return medicine


def add_stock(medicine, quantity, user):
    if not isinstance(quantity, int) or quantity < 1:
        raise PharmacyError('Quantity must be at least 1.')
    with transaction.atomic():
        medicine = Medicine.objects.select_for_update().get(pk=medicine.pk)
        medicine.quantity += quantity
        medicine.save(update_fields=['quantity'])
        _movement(medicine, StockMovement.Kind.STOCK_IN, quantity, 'Restock', user)
    return medicine


def reference_for(prescription, line):
    return f'{prescription.prescription_id}#{line}'


def line_is_dispensed(prescription, line):
    return StockMovement.objects.filter(kind=StockMovement.Kind.ISSUE, reference=reference_for(prescription, line)).exists()


def issue(medicine, quantity, user, prescription=None, line=None):
    """Issue stock as an authorized sale, or against one line of a prescription."""
    if not isinstance(quantity, int) or quantity < 1:
        raise PharmacyError('Quantity must be at least 1.')
    with transaction.atomic():
        medicine = Medicine.objects.select_for_update().get(pk=medicine.pk)
        reference = 'SALE'
        if prescription is not None:
            prescription = Prescription.objects.select_for_update().select_related('record').get(pk=prescription.pk)
            if prescription.record.status != VisitRecord.Status.COMPLETED:
                raise PharmacyError('This prescription belongs to a visit record that is not completed yet.')
            count = prescription.items.count()
            if not isinstance(line, int) or not 1 <= line <= count:
                raise PharmacyError(f'Line number must be between 1 and {count}.')
            if line_is_dispensed(prescription, line):
                raise PharmacyError(f'Line {line} of {prescription.prescription_id} has already been dispensed.')
            reference = reference_for(prescription, line)
        if is_expired(medicine):
            raise PharmacyError(f'{medicine.name} expired on {medicine.expiry_date} and cannot be issued.')
        if quantity > medicine.quantity:
            raise PharmacyError(f'Not enough stock: only {medicine.quantity} of {medicine.name} available.')
        medicine.quantity -= quantity
        medicine.save(update_fields=['quantity'])
        movement = _movement(medicine, StockMovement.Kind.ISSUE, quantity, reference, user)
    return medicine, movement
