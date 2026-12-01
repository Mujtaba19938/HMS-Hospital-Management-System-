"""Emergency page (a practice simulation, not real triage). The notebook's roles: Admin, Receptionist and Doctor
register cases and see the queue; only Admin and Doctor take clinical steps (assign a doctor, start treatment,
transfer, close, change priority). Pharmacists and Patients get a 403 page."""
from urllib.parse import quote

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import User
from accounts.permissions import role_required

from . import services
from .forms import AssignForm, CloseForm, PriorityForm, RegisterForm, TransferForm
from .models import EmergencyCase

Role = User.Role
STAFF = (Role.ADMIN, Role.RECEPTIONIST, Role.DOCTOR)
CLINICAL = (Role.ADMIN, Role.DOCTOR)
PAGE_SIZE = 25
STATUSES = list(EmergencyCase.Status.values)
ACTIONS = ('assign', 'start', 'transfer', 'close', 'priority')


def _waited(case, now):
    """How long an open case has been waiting since arrival, as "2 h 05 min" (or "not yet arrived")."""
    minutes = int((now - case.arrival_time).total_seconds() // 60)
    if minutes < 0:
        return 'not yet arrived'
    if minutes < 60:
        return f'{minutes} min'
    if minutes < 60 * 48:
        return f'{minutes // 60} h {minutes % 60:02d} min'
    return f'{minutes // (60 * 24)} days'


@role_required(*STAFF)
def case_queue(request):
    now = timezone.now()
    rows = list(services.queue())
    for case in rows:
        case.waited = _waited(case, now)
    counts = {p: sum(1 for c in rows if c.priority == p) for p in services.PRIORITIES}
    return render(request, 'emergency/queue.html', {'rows': rows, 'counts': counts, 'can_treat': request.user.role in CLINICAL})


@role_required(*STAFF)
def case_list(request):
    status = request.GET.get('status', '')
    if status not in STATUSES:
        status = ''
    text = request.GET.get('q', '').strip()[:60]
    rows = EmergencyCase.objects.select_related('doctor', 'patient')
    if status:
        rows = rows.filter(status=status)
    if text:
        rows = rows.filter(Q(case_id__iexact=text) | Q(patient__patient_id__iexact=text) | Q(patient_name__icontains=text))
    page = Paginator(rows.order_by('-arrival_time', '-pk'), PAGE_SIZE).get_page(request.GET.get('page'))
    keep = '&'.join(f'{k}={quote(v)}' for k, v in (('q', text), ('status', status)) if v)
    return render(request, 'emergency/list.html', {'page': page, 'q': text, 'status': status, 'statuses': STATUSES, 'keep': keep})


@role_required(*STAFF)
def case_new(request):
    initial = {}
    code = request.GET.get('patient', '').strip()[:10]
    if code:
        initial['patient_id'] = code
    form = RegisterForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        try:
            case = services.register(form.patient, data.get('patient_name'), data['reason'], data['priority'], data.get('arrival_time'))
        except services.EmergencyError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f'Case {case.case_id} registered for {case.patient_name} ({case.priority}).')
            return redirect('emergency:case-detail', case_id=case.case_id)
    return render(request, 'emergency/form.html', {'form': form, 'now': timezone.localtime().strftime('%Y-%m-%dT%H:%M')})


def _forms(data=None, which=None):
    """The action forms on the detail page; only the one that was sent is bound."""
    built = {'assign': AssignForm, 'priority': PriorityForm, 'transfer': TransferForm, 'close': CloseForm}
    return {name: cls(data if name == which else None, prefix=name) for name, cls in built.items()}


@role_required(*STAFF)
def case_detail(request, case_id, forms=None):
    case = get_object_or_404(EmergencyCase.objects.select_related('doctor', 'patient'), case_id__iexact=case_id)
    forms = forms or _forms()
    if not forms['priority'].is_bound:
        forms['priority'].initial = {'priority': case.priority}
    if not forms['assign'].is_bound and case.doctor_id:
        forms['assign'].initial = {'doctor': case.doctor_id}
    allowed = services.ALLOWED_MOVES[case.status]
    return render(request, 'emergency/detail.html', {
        'case': case, 'forms': forms, 'can_treat': request.user.role in CLINICAL,
        'can_assign': case.status in ('Waiting', 'Assigned'), 'can_start': 'In Treatment' in allowed,
        'can_transfer': 'Transferred' in allowed, 'can_close': 'Closed' in allowed,
        'can_reprioritize': case.status in services.QUEUE_STATUSES,
        'waited': _waited(case, timezone.now()) if case.status in services.QUEUE_STATUSES else '',
    })


@role_required(*CLINICAL)
def case_action(request, case_id, action):
    if request.method != 'POST' or action not in ACTIONS:
        return redirect('emergency:case-detail', case_id=case_id)
    case = get_object_or_404(EmergencyCase, case_id__iexact=case_id)
    forms = _forms(request.POST, action)
    form = forms.get(action)
    if form is not None and not form.is_valid():
        return case_detail(request, case_id, forms=forms)
    try:
        if action == 'assign':
            doctor = form.cleaned_data['doctor']
            services.assign_doctor(case, doctor)
            text = f'Case {case.case_id} assigned to {doctor.name}.'
        elif action == 'start':
            services.start_treatment(case)
            text = f'Treatment started for case {case.case_id}.'
        elif action == 'transfer':
            destination = form.cleaned_data['destination']
            services.transfer(case, destination)
            text = f'Case {case.case_id} transferred to {destination}.'
        elif action == 'close':
            services.close(case, form.cleaned_data['outcome'])
            text = f'Case {case.case_id} closed.'
        else:
            _, old = services.change_priority(case, form.cleaned_data['priority'])
            new = form.cleaned_data['priority']
            text = f'Case {case.case_id} priority changed from {old} to {new}.' if old != new else f'Case {case.case_id} is already {new}.'
    except services.EmergencyError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, text)
    return redirect('emergency:case-detail', case_id=case.case_id)
