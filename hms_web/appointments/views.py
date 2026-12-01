"""Appointments page. The notebook's roles: Admin and Receptionist book, reschedule, cancel, check in and mark
no-show; only Admin and Doctor complete. Admin, Receptionist and Doctor can look appointments up."""
from datetime import timedelta
from urllib.parse import quote

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import role_required
from dashboard.services import DateRange
from dashboard.services.ranges import parse_date
from doctors.models import Doctor
from patients.models import Patient

from . import services
from .forms import BookForm, RescheduleForm
from .models import ACTIVE_STATUSES, Appointment

Role = User.Role
LOOKUP = (Role.ADMIN, Role.RECEPTIONIST, Role.DOCTOR)
FRONT_DESK = (Role.ADMIN, Role.RECEPTIONIST)
ACTION_ROLES = {'check-in': FRONT_DESK, 'no-show': FRONT_DESK, 'cancel': FRONT_DESK, 'complete': (Role.ADMIN, Role.DOCTOR)}
PAGE_SIZE = 25


def _filters(params, today):
    """Dates (default: today and the next 6 days), status, doctor and a patient search from the address."""
    problems = []
    start, end = params.get('from', ''), params.get('to', '')
    if params.get('all') == '1':
        date_range = None
    else:
        try:
            date_range = DateRange(parse_date(start), parse_date(end)) if start and end else DateRange(today, today + timedelta(days=6))
        except ValueError as error:
            problems.append(f'{error} Showing today and the next 6 days instead.')
            date_range = DateRange(today, today + timedelta(days=6))
    status = params.get('status', '')
    if status and status not in Appointment.Status.values:
        problems.append('That status does not exist, so all statuses are shown.')
        status = ''
    doctor = params.get('doctor', '')
    if doctor and not Doctor.objects.filter(doctor_id=doctor).exists():
        problems.append('That doctor does not exist, so all doctors are shown.')
        doctor = ''
    return {'range': date_range, 'status': status, 'doctor': doctor, 'q': params.get('q', '').strip()[:60]}, problems


def find_appointments(f):
    rows = Appointment.objects.select_related('patient', 'doctor')
    if f['range']:
        rows = rows.filter(date__range=(f['range'].start, f['range'].end))
    if f['status']:
        rows = rows.filter(status=f['status'])
    if f['doctor']:
        rows = rows.filter(doctor__doctor_id=f['doctor'])
    if f['q']:
        rows = rows.filter(Q(patient__patient_id__iexact=f['q']) | Q(patient__name__icontains=f['q']) | Q(appointment_id__iexact=f['q']))
    return rows.order_by('date', 'slot', 'appointment_id')


@role_required(*LOOKUP)
def appointment_list(request):
    today = timezone.localdate()
    f, problems = _filters(request.GET, today)
    page = Paginator(find_appointments(f), PAGE_SIZE).get_page(request.GET.get('page'))
    keep = {'q': f['q'], 'status': f['status'], 'doctor': f['doctor']}
    if f['range'] is None:
        keep['all'] = '1'
    elif f['range']:
        keep.update({'from': f['range'].start.isoformat(), 'to': f['range'].end.isoformat()})
    keep_text = '&'.join(f'{k}={quote(v)}' for k, v in keep.items() if v)

    def link(label, start, end):
        query = {**{k: v for k, v in keep.items() if k not in ('all', 'from', 'to', 'page')}, 'from': start.isoformat(), 'to': end.isoformat()}
        active = f['range'] == DateRange(start, end)
        return {'label': label, 'active': active, 'query': '?' + '&'.join(f'{k}={quote(v)}' for k, v in query.items() if v)}

    presets = [link('Today', today, today), link('Next 7 days', today, today + timedelta(days=6)),
               link('Last 30 days', today - timedelta(days=29), today), link('Next 30 days', today, today + timedelta(days=29))]
    all_query = '?' + '&'.join(f'{k}={quote(v)}' for k, v in {**{k: v for k, v in keep.items() if k not in ('all', 'from', 'to')}, 'all': '1'}.items() if v)
    presets.append({'label': 'All dates', 'active': f['range'] is None, 'query': all_query})
    return render(request, 'appointments/list.html', {
        'page': page, 'f': f, 'problems': problems, 'keep': keep_text, 'presets': presets,
        'statuses': Appointment.Status.values, 'doctors': Doctor.objects.order_by('name'),
        'can_book': request.user.role in FRONT_DESK, 'today': today,
    })


def _actions(user, appointment):
    """The buttons this person may press on this appointment right now."""
    actions = []
    for action, (from_statuses, _, verb) in services.TRANSITIONS.items():
        if user.role in ACTION_ROLES[action] and appointment.status in from_statuses:
            actions.append({'key': action, 'label': verb.capitalize() if action != 'no-show' else 'Mark no-show'})
    return actions


@role_required(*LOOKUP)
def appointment_detail(request, appointment_id):
    appointment = get_object_or_404(Appointment.objects.select_related('patient', 'doctor'), appointment_id__iexact=appointment_id)
    return render(request, 'appointments/detail.html', {
        'a': appointment, 'actions': _actions(request.user, appointment),
        'can_reschedule': request.user.role in FRONT_DESK and appointment.status in ACTIVE_STATUSES,
        'visit_record': getattr(appointment, 'visit_record', None) if request.user.role in (Role.ADMIN, Role.DOCTOR) else None,
    })


@role_required(*FRONT_DESK)
def appointment_new(request):
    initial = {'patient_id': request.GET.get('patient', ''), 'doctor': request.GET.get('doctor', '')}
    form = BookForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        try:
            appointment = services.book(form.patient, form.cleaned_data['doctor'], form.cleaned_data['date'], form.cleaned_data['slot'])
        except services.AppointmentError as error:
            form.add_error('slot', str(error))
        else:
            messages.success(request, f'Appointment {appointment.appointment_id} booked for {appointment.date.day} {appointment.date:%b %Y} at {appointment.slot:%H:%M}.')
            return redirect('appointments:appointment-detail', appointment_id=appointment.appointment_id)
    return render(request, 'appointments/form.html', {'form': form, 'title': 'Book an appointment', 'appointment': None})


@role_required(*FRONT_DESK)
def appointment_reschedule(request, appointment_id):
    appointment = get_object_or_404(Appointment.objects.select_related('patient', 'doctor'), appointment_id__iexact=appointment_id)
    if appointment.status not in ACTIVE_STATUSES:
        messages.error(request, f'Only Booked or Checked-in appointments can be rescheduled (this one is {appointment.status}).')
        return redirect('appointments:appointment-detail', appointment_id=appointment.appointment_id)
    form = RescheduleForm(request.POST or None, appointment=appointment, initial={'date': appointment.date, 'slot': f'{appointment.slot:%H:%M}'})
    if request.method == 'POST' and form.is_valid():
        try:
            services.reschedule(appointment, form.cleaned_data['date'], form.cleaned_data['slot'])
        except services.AppointmentError as error:
            form.add_error('slot', str(error))
        else:
            messages.success(request, f'{appointment.appointment_id} moved to {appointment.date.day} {appointment.date:%b %Y} at {appointment.slot:%H:%M}.')
            return redirect('appointments:appointment-detail', appointment_id=appointment.appointment_id)
    return render(request, 'appointments/form.html', {'form': form, 'title': f'Reschedule {appointment.appointment_id}', 'appointment': appointment})


@role_required(*LOOKUP)
@require_POST
def appointment_action(request, appointment_id, action):
    appointment = get_object_or_404(Appointment, appointment_id__iexact=appointment_id)
    if action not in services.TRANSITIONS:
        raise Http404('No such action.')
    if request.user.role not in ACTION_ROLES[action]:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    try:
        done = services.change_status(appointment, action)
    except services.AppointmentError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f'Appointment {done.appointment_id} is now {done.status}.')
    return redirect('appointments:appointment-detail', appointment_id=appointment.appointment_id)


@role_required(*FRONT_DESK)
def free_slots(request):
    """The free times of one doctor on one date, as JSON, so the form can offer them as buttons."""
    doctor_key = request.GET.get('doctor', '')
    doctor = Doctor.objects.filter(pk=int(doctor_key)).first() if doctor_key.isdigit() else None
    try:
        day = parse_date(request.GET.get('date', ''))
    except ValueError as error:
        return JsonResponse({'error': str(error)}, status=400)
    if doctor is None:
        return JsonResponse({'error': 'Choose a doctor first.'}, status=400)
    ignore = Appointment.objects.filter(appointment_id=request.GET.get('ignore', '')).first()
    slots = services.free_slots(doctor, day, ignore)
    reason = '' if slots else (f'{doctor.name} does not work on {services.weekday_name(day)}.'
                               if services.weekday_name(day) not in doctor.working_days else 'Every time that day is already booked.')
    return JsonResponse({'doctor': doctor.name, 'date': day.isoformat(), 'slots': slots, 'reason': reason})
