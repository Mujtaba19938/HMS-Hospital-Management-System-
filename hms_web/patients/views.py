"""Patients: find, register, view, edit and archive. The notebook's rules:
Admin and Receptionist register and edit; Admin, Receptionist and Doctor look patients up; only Admin archives;
a patient with a current admission cannot be archived; nobody is ever deleted."""
from urllib.parse import quote

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import role_required
from dashboard.services import cents
from inpatient.models import Admission

from .forms import PatientForm
from .models import Patient

Role = User.Role
LOOKUP = (Role.ADMIN, Role.RECEPTIONIST, Role.DOCTOR)
FRONT_DESK = (Role.ADMIN, Role.RECEPTIONIST)
PAGE_SIZE = 20
STATUS_CHOICES = [('active', 'Active'), ('archived', 'Archived'), ('all', 'All')]


def search_patients(text='', status='active'):
    """Patients matching an exact ID, part of a name or part of a contact number (the notebook's search)."""
    patients = Patient.objects.all()
    if status == 'active':
        patients = patients.filter(status=Patient.Status.ACTIVE)
    elif status == 'archived':
        patients = patients.filter(status=Patient.Status.ARCHIVED)
    text = text.strip()
    if text:
        patients = patients.filter(Q(patient_id__iexact=text) | Q(name__icontains=text) | Q(contact__contains=text))
    return patients.order_by('patient_id')


@role_required(*LOOKUP)
def patient_list(request):
    status = request.GET.get('status', 'active')
    if status not in dict(STATUS_CHOICES):
        status = 'active'
    text = request.GET.get('q', '').strip()[:60]
    page = Paginator(search_patients(text, status), PAGE_SIZE).get_page(request.GET.get('page'))
    keep = '&'.join(f'{k}={quote(v)}' for k, v in (('q', text), ('status', status)) if v)
    return render(request, 'patients/list.html', {
        'page': page, 'q': text, 'status': status, 'status_choices': STATUS_CHOICES, 'keep': keep,
        'can_register': request.user.role in FRONT_DESK,
    })


def _invoice_status(total, paid):
    if total == 0 or paid >= total:
        return 'Paid'
    return 'Unpaid' if paid <= 0 else 'Partially Paid'


def _profile(patient, role):
    """What a role may see on a patient's page: visits only for Admin and Doctor, bills only for Admin and Receptionist."""
    profile = {
        'appointments': list(patient.appointments.select_related('doctor').order_by('-date', '-slot')[:10]),
        'appointment_count': patient.appointments.count(),
        'admissions': list(patient.admissions.select_related('bed', 'doctor').order_by('-admission_date')[:10]),
        'visits': None, 'invoices': None,
    }
    if role in (Role.ADMIN, Role.DOCTOR):
        profile['visits'] = list(patient.visit_records.select_related('doctor').order_by('-visit_date', '-record_id')[:10])
    if role in (Role.ADMIN, Role.RECEPTIONIST):
        invoices = patient.invoices.annotate(paid_sum=Sum('payments__amount')).order_by('-date', '-invoice_id')[:10]
        profile['invoices'] = [{'id': i.invoice_id, 'date': i.date, 'total': i.total, 'paid': cents(i.paid_sum),
                                'owed': i.total - cents(i.paid_sum), 'status': _invoice_status(i.total, cents(i.paid_sum))}
                               for i in invoices]
    return profile


@role_required(*LOOKUP)
def patient_detail(request, patient_id):
    patient = get_object_or_404(Patient, patient_id__iexact=patient_id)
    admitted = patient.admissions.filter(status=Admission.Status.ADMITTED).exists()
    return render(request, 'patients/detail.html', {
        'patient': patient, 'admitted': admitted, 'profile': _profile(patient, request.user.role),
        'can_edit': request.user.role in FRONT_DESK, 'can_archive': request.user.role == Role.ADMIN,
    })


@role_required(*FRONT_DESK)
def patient_new(request):
    form = PatientForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        patient = form.save()
        messages.success(request, f'{patient.name} was registered with ID {patient.patient_id}.')
        return redirect('patients:patient-detail', patient_id=patient.patient_id)
    return render(request, 'patients/form.html', {'form': form, 'title': 'Register a patient', 'patient': None})


@role_required(*FRONT_DESK)
def patient_edit(request, patient_id):
    patient = get_object_or_404(Patient, patient_id__iexact=patient_id)
    form = PatientForm(request.POST or None, instance=patient)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'{patient.patient_id} was updated.')
        return redirect('patients:patient-detail', patient_id=patient.patient_id)
    return render(request, 'patients/form.html', {'form': form, 'title': f'Edit {patient.name}', 'patient': patient})


@role_required(Role.ADMIN)
@require_POST
def patient_set_status(request, patient_id, status):
    """Archive or restore. A patient who is in a bed right now cannot be archived."""
    patient = get_object_or_404(Patient, patient_id__iexact=patient_id)
    target = {'archive': Patient.Status.ARCHIVED, 'restore': Patient.Status.ACTIVE}.get(status)
    if target is None:
        raise Http404('No such action.')
    if patient.status == target:
        messages.error(request, f'{patient.patient_id} is already {target}.')
    elif target == Patient.Status.ARCHIVED and patient.admissions.filter(status=Admission.Status.ADMITTED).exists():
        messages.error(request, 'A patient with an active admission cannot be archived.')
    else:
        patient.status = target
        patient.save(update_fields=['status'])
        messages.success(request, f'{patient.patient_id} is now {target}.')
    return redirect('patients:patient-detail', patient_id=patient.patient_id)
