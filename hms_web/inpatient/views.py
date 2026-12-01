"""Admissions page. The notebook's roles: Admin and Receptionist admit, discharge and view; only Admin adds beds
or puts a bed under maintenance."""
from urllib.parse import quote

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import role_required
from core.constants import BED_RATES
from dashboard.services.ranges import parse_date

from . import services
from .forms import AdmitForm, BedForm, DischargeForm
from .models import Admission, Bed

Role = User.Role
FRONT_DESK = (Role.ADMIN, Role.RECEPTIONIST)
PAGE_SIZE = 25
VIEWS = [('current', 'In hospital now'), ('history', 'All admissions'), ('beds', 'Beds')]


def _money(value):
    return f'Rs {value:,.2f}'


@role_required(*FRONT_DESK)
def admission_list(request):
    view = request.GET.get('view', 'current')
    if view not in dict(VIEWS):
        view = 'current'
    counts = {'occupied': Bed.objects.filter(status='Occupied').count(), 'available': Bed.objects.filter(status='Available').count(),
              'maintenance': Bed.objects.filter(status='Maintenance').count()}
    context = {'view': view, 'views': VIEWS, 'counts': counts, 'is_admin': request.user.role == Role.ADMIN, 'today': timezone.localdate()}

    if view == 'beds':
        beds = list(Bed.objects.order_by('ward', 'room', 'bed_id'))
        occupant = {a.bed_id: a for a in Admission.objects.filter(status='Admitted').select_related('patient')}
        wards = {}
        for bed in beds:
            wards.setdefault(bed.ward, []).append({'bed': bed, 'admission': occupant.get(bed.pk), 'rate': _money(BED_RATES[bed.bed_type])})
        context['wards'] = wards
    else:
        rows = Admission.objects.select_related('patient', 'bed', 'doctor')
        text = request.GET.get('q', '').strip()[:60]
        status = request.GET.get('status', '')
        if view == 'current':
            rows, status = rows.filter(status=Admission.Status.ADMITTED), ''
        elif status in Admission.Status.values:
            rows = rows.filter(status=status)
        else:
            status = ''
        if text:
            rows = rows.filter(Q(patient__patient_id__iexact=text) | Q(patient__name__icontains=text) | Q(admission_id__iexact=text) | Q(bed__bed_id__iexact=text))
        order = ('admission_date', 'admission_id') if view == 'current' else ('-admission_date', '-admission_id')
        page = Paginator(rows.order_by(*order), PAGE_SIZE).get_page(request.GET.get('page'))
        keep = '&'.join(f'{k}={quote(v)}' for k, v in (('view', view), ('q', text), ('status', status)) if v)
        context.update({'page': page, 'q': text, 'status': status, 'keep': keep, 'statuses': Admission.Status.values})
    return render(request, 'inpatient/list.html', context)


@role_required(*FRONT_DESK)
def admission_detail(request, admission_id):
    admission = get_object_or_404(Admission.objects.select_related('patient', 'bed', 'doctor'), admission_id__iexact=admission_id)
    return render(request, 'inpatient/detail.html', {'a': admission, 'admitted': admission.status == Admission.Status.ADMITTED})


@role_required(*FRONT_DESK)
def admission_new(request):
    initial = {'patient_id': request.GET.get('patient', ''), 'bed': request.GET.get('bed', '')}
    form = AdmitForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        try:
            admission = services.admit(form.patient, form.cleaned_data['bed'], form.cleaned_data['doctor'], form.cleaned_data['reason'],
                                       form.cleaned_data['admission_date'])
        except services.InpatientError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f'{admission.patient.name} admitted to bed {admission.bed.bed_id} ({admission.admission_id}).')
            return redirect('inpatient:admission-detail', admission_id=admission.admission_id)
    return render(request, 'inpatient/form.html', {'form': form, 'title': 'Admit a patient', 'submit': 'Admit patient',
                                                   'cancel': 'inpatient:admission-list', 'rates': BED_RATES, 'no_beds': not form.fields['bed'].queryset.exists()})


@role_required(*FRONT_DESK)
def admission_discharge(request, admission_id):
    admission = get_object_or_404(Admission.objects.select_related('patient', 'bed', 'doctor'), admission_id__iexact=admission_id)
    if admission.status != Admission.Status.ADMITTED:
        messages.error(request, 'Patient is not currently admitted.')
        return redirect('inpatient:admission-detail', admission_id=admission.admission_id)
    form = DischargeForm(request.POST or None, admission=admission)
    preview = None
    if request.method == 'GET' and request.GET.get('date'):                    # ?date= previews the charge for another day
        try:
            form.fields['discharge_date'].initial = parse_date(request.GET['date'])
        except ValueError:
            pass
    day = form['discharge_date'].value() if request.method == 'POST' else form.fields['discharge_date'].initial
    if form.is_bound and form.is_valid():
        day = form.cleaned_data['discharge_date']
        try:
            done = services.discharge(admission, day)
        except services.InpatientError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f'{done.patient.name} discharged. {done.room_days} billable day(s) x {_money(done.daily_rate)} = {_money(done.room_charge)} room charge.')
            return redirect('inpatient:admission-detail', admission_id=done.admission_id)
    if hasattr(day, 'year') and day >= admission.admission_date:
        days, charge = services.room_charge(admission, day)
        preview = {'days': days, 'charge': _money(charge)}
    return render(request, 'inpatient/form.html', {'form': form, 'title': f'Discharge {admission.patient.name}', 'submit': 'Discharge patient',
                                                   'cancel': 'inpatient:admission-list', 'admission': admission, 'preview': preview})


@role_required(Role.ADMIN)
def bed_new(request):
    form = BedForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        bed = form.save()
        messages.success(request, f'Bed {bed.bed_id} added ({bed.bed_type}, {bed.ward}, room {bed.room}).')
        return redirect('/admissions/?view=beds')
    return render(request, 'inpatient/form.html', {'form': form, 'title': 'Add a bed', 'submit': 'Add bed', 'cancel': 'inpatient:admission-list'})


@role_required(Role.ADMIN)
@require_POST
def bed_status(request, bed_id, action):
    bed = get_object_or_404(Bed, bed_id__iexact=bed_id)
    if action not in ('maintenance', 'available'):
        raise Http404('No such action.')
    try:
        bed = services.set_maintenance(bed, action == 'maintenance')
    except services.InpatientError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f'Bed {bed.bed_id} is now under maintenance.' if action == 'maintenance' else f'Bed {bed.bed_id} is available again.')
    return redirect('/admissions/?view=beds')
