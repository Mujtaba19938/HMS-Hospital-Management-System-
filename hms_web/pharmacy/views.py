"""Pharmacy page. The notebook's roles: Admin and Pharmacist add and update medicines, add stock and issue;
Admin, Pharmacist and Doctor can view a prescription (its items only, never the diagnosis)."""
from urllib.parse import quote

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import role_required
from clinical.models import Prescription, VisitRecord

from . import services
from .forms import DispenseForm, MedicineEditForm, MedicineForm, QuantityForm
from .models import Medicine, StockMovement

Role = User.Role
STAFF = (Role.ADMIN, Role.PHARMACIST)
PRESCRIPTION_VIEWERS = (Role.ADMIN, Role.PHARMACIST, Role.DOCTOR)
PAGE_SIZE = 25
SHOWS = [('all', 'All medicines'), ('low', 'Low stock'), ('expired', 'Expired'), ('soon', 'Expiring soon')]


@role_required(*STAFF)
def medicine_list(request):
    today = timezone.localdate()
    filters = services.alert_filters(today)
    show = request.GET.get('show', 'all')
    if show not in dict(SHOWS):
        show = 'all'
    text = request.GET.get('q', '').strip()[:60]
    rows = Medicine.objects.all()
    if show != 'all':
        rows = rows.filter(filters[show])
    if text:
        rows = rows.filter(Q(medicine_id__iexact=text) | Q(name__icontains=text))
    if show == 'low':
        order = ('quantity', 'medicine_id')
    elif show in ('expired', 'soon'):
        order = ('expiry_date', 'medicine_id')
    else:
        order = ('medicine_id',)
    page = Paginator(rows.order_by(*order), PAGE_SIZE).get_page(request.GET.get('page'))
    counts = {key: Medicine.objects.filter(q).count() for key, q in filters.items()}
    for medicine in page.object_list:
        medicine.tags = _tags(medicine, today)
    keep = '&'.join(f'{k}={quote(v)}' for k, v in (('show', show), ('q', text)) if v)
    return render(request, 'pharmacy/list.html', {
        'page': page, 'show': show, 'shows': SHOWS, 'q': text, 'keep': keep, 'counts': counts, 'today': today,
    })


def _tags(medicine, today):
    tags = []
    if medicine.expiry_date < today:
        tags.append(('Expired', 'bad'))
    elif (medicine.expiry_date - today).days <= 30:
        tags.append(('Expires soon', 'warn'))
    if medicine.quantity == 0:
        tags.append(('Out of stock', 'bad'))
    elif medicine.quantity < 10:
        tags.append(('Low stock', 'warn'))
    return tags


@role_required(*STAFF)
def medicine_detail(request, medicine_id, quantity_form=None, issue_form=None):
    medicine = get_object_or_404(Medicine, medicine_id__iexact=medicine_id)
    today = timezone.localdate()
    movements = medicine.movements.select_related('performed_by').order_by('-date', '-movement_id')[:50]
    return render(request, 'pharmacy/detail.html', {
        'm': medicine, 'movements': movements, 'tags': _tags(medicine, today), 'expired': medicine.expiry_date < today,
        'stock_form': quantity_form or QuantityForm(), 'issue_form': issue_form or QuantityForm(),
    })


@role_required(*STAFF)
def medicine_new(request):
    form = MedicineForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        medicine = services.create_medicine(form.cleaned_data, request.user)
        messages.success(request, f'Medicine {medicine.name} added with ID {medicine.medicine_id}.')
        return redirect('pharmacy:medicine-detail', medicine_id=medicine.medicine_id)
    return render(request, 'pharmacy/form.html', {'form': form, 'title': 'Add a medicine', 'submit': 'Add medicine', 'medicine': None})


@role_required(*STAFF)
def medicine_edit(request, medicine_id):
    medicine = get_object_or_404(Medicine, medicine_id__iexact=medicine_id)
    form = MedicineEditForm(request.POST or None, instance=medicine)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'Medicine {medicine.medicine_id} updated.')
        return redirect('pharmacy:medicine-detail', medicine_id=medicine.medicine_id)
    return render(request, 'pharmacy/form.html', {'form': form, 'title': f'Edit {medicine.name}', 'submit': 'Save changes', 'medicine': medicine})


@role_required(*STAFF)
@require_POST
def medicine_stock(request, medicine_id):
    medicine = get_object_or_404(Medicine, medicine_id__iexact=medicine_id)
    form = QuantityForm(request.POST)
    if form.is_valid():
        done = services.add_stock(medicine, form.cleaned_data['quantity'], request.user)
        messages.success(request, f'Added {form.cleaned_data["quantity"]} x {done.name}. Stock is now {done.quantity}.')
        return redirect('pharmacy:medicine-detail', medicine_id=medicine.medicine_id)
    return medicine_detail(request, medicine_id, quantity_form=form)


@role_required(*STAFF)
@require_POST
def medicine_issue(request, medicine_id):
    medicine = get_object_or_404(Medicine, medicine_id__iexact=medicine_id)
    form = QuantityForm(request.POST)
    if form.is_valid():
        try:
            done, movement = services.issue(medicine, form.cleaned_data['quantity'], request.user)
        except services.PharmacyError as error:
            form.add_error('quantity', str(error))
        else:
            messages.success(request, f'Issued {movement.quantity} x {done.name} (SALE). Stock left {done.quantity}. Cost Rs {movement.quantity * done.price:,.2f}.')
            return redirect('pharmacy:medicine-detail', medicine_id=medicine.medicine_id)
    return medicine_detail(request, medicine_id, issue_form=form)


# ---------------------------------------------------------------------------- prescriptions

@role_required(*PRESCRIPTION_VIEWERS)
def prescription_lookup(request):
    code = request.GET.get('code', '').strip()
    if code:
        found = Prescription.objects.filter(prescription_id__iexact=code).first()
        if found:
            return redirect('pharmacy:prescription', prescription_id=found.prescription_id)
        messages.error(request, 'Prescription not found.')
    recent = (Prescription.objects.filter(record__status=VisitRecord.Status.COMPLETED).select_related('record__patient', 'record__doctor')
              .order_by('-record__visit_date', '-prescription_id')[:15])
    return render(request, 'pharmacy/prescriptions.html', {'recent': recent, 'code': code, 'can_dispense': request.user.role in STAFF})


def _prescription_context(prescription, user, forms=None):
    record = prescription.record
    items = []
    for item in prescription.items.all():
        dispensed = services.line_is_dispensed(prescription, item.line)
        items.append({'item': item, 'dispensed': dispensed, 'form': (forms or {}).get(item.line) or DispenseForm(initial={'quantity': 1})})
    return {'rx': prescription, 'record': record, 'items': items, 'can_dispense': user.role in STAFF}


@role_required(*PRESCRIPTION_VIEWERS)
def prescription_detail(request, prescription_id, forms=None):
    prescription = get_object_or_404(Prescription.objects.select_related('record__patient', 'record__doctor'), prescription_id__iexact=prescription_id)
    if prescription.record.status != VisitRecord.Status.COMPLETED:
        messages.error(request, 'This prescription is not final yet (the visit record is still a draft).')
        return redirect('pharmacy:prescriptions')
    return render(request, 'pharmacy/prescription.html', _prescription_context(prescription, request.user, forms))


@role_required(*STAFF)
@require_POST
def prescription_dispense(request, prescription_id, line):
    prescription = get_object_or_404(Prescription.objects.select_related('record'), prescription_id__iexact=prescription_id)
    form = DispenseForm(request.POST)
    if form.is_valid():
        try:
            done, movement = services.issue(form.cleaned_data['medicine'], form.cleaned_data['quantity'], request.user, prescription, line)
        except services.PharmacyError as error:
            messages.error(request, str(error))          # shown at the top of the page, which also covers a line that is no longer open
        else:
            messages.success(request, f'Issued {movement.quantity} x {done.name} ({movement.reference}). Stock left {done.quantity}. Cost Rs {movement.quantity * done.price:,.2f}.')
            return redirect('pharmacy:prescription', prescription_id=prescription.prescription_id)
    return prescription_detail(request, prescription_id, forms={line: form})
