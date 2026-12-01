from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from core.demo_data import DEMO_LOGINS

from .forms import HmsAuthenticationForm
from .models import User
from .permissions import can_open

# The one-line summary under each role's home page heading
ROLE_INTRO = {
    User.Role.ADMIN: 'The admin dashboard and reports.',
    User.Role.DOCTOR: 'Your appointments, visit records, prescriptions and emergency cases.',
    User.Role.RECEPTIONIST: 'Today at the front desk: arrivals, beds, unpaid bills and the emergency queue.',
    User.Role.PHARMACIST: 'Prescriptions to dispense, medicine stock and stock alerts.',
    User.Role.PATIENT: 'Your profile, appointments, prescriptions and bills.',
}


def home_url_for(user):
    """Where a signed-in person starts: the Overview for an Admin, their welcome page for everyone else."""
    return reverse('dashboard:overview') if user.role == User.Role.ADMIN else reverse('welcome')


class HmsLoginView(LoginView):
    template_name = 'accounts/login.html'
    authentication_form = HmsAuthenticationForm
    redirect_authenticated_user = True

    def get_default_redirect_url(self):
        return home_url_for(self.request.user)

    def get_redirect_url(self):
        """Follow `?next=` only to a page of this site that the person's role may open; otherwise go home."""
        url = super().get_redirect_url()             # Django has already refused other sites here
        if url and self.request.user.is_authenticated and not can_open(self.request.user, url):
            return ''
        return url

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # The demo accounts are shown only while DEBUG is on, i.e. on a developer's own computer.
        context['demo_logins'] = DEMO_LOGINS if settings.DEBUG else []
        return context


@login_required
def welcome(request):
    """Each role's own home page (the notebook's role dashboards). An Admin goes straight to the Overview."""
    from dashboard.services import roles     # imported here: dashboard already imports from accounts

    user, role = request.user, request.user.role
    if role == User.Role.ADMIN:
        return redirect('dashboard:overview')
    builders = {
        User.Role.DOCTOR: lambda: roles.doctor_home(user.doctor),
        User.Role.RECEPTIONIST: roles.receptionist_home,
        User.Role.PHARMACIST: roles.pharmacist_home,
        User.Role.PATIENT: lambda: roles.patient_portal(user.patient),
    }
    context = {'intro': ROLE_INTRO[role], 'today': timezone.localdate(), **builders[role]()}
    return render(request, f'dashboard/home/{role.lower()}.html', context)
