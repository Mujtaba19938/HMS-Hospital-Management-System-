"""The top navigation. One list describes every page of the finished app; the pages that are not built
yet are shown greyed out, so the layout is already the final one. A role only sees the entries it may use."""
from dataclasses import dataclass

from django.urls import reverse

from accounts.models import User

Role = User.Role


@dataclass(frozen=True)
class NavItem:
    label: str
    roles: tuple
    url_name: str = ''                 # empty while the page does not exist yet
    active_names: tuple = ()           # url names that count as "being on this item"


NAV_ITEMS = [
    NavItem('Home', tuple(Role.values), active_names=('overview', 'welcome')),
    NavItem('Patients', (Role.ADMIN, Role.RECEPTIONIST, Role.DOCTOR), url_name='patients:patient-list', active_names=('patient-list', 'patient-detail', 'patient-new', 'patient-edit')),
    NavItem('Appointments', (Role.ADMIN, Role.RECEPTIONIST, Role.DOCTOR), url_name='appointments:appointment-list',
            active_names=('appointment-list', 'appointment-detail', 'appointment-new', 'appointment-reschedule')),
    NavItem('Admissions', (Role.ADMIN, Role.RECEPTIONIST), url_name='inpatient:admission-list',
            active_names=('admission-list', 'admission-detail', 'admission-new', 'admission-discharge', 'bed-new')),
    NavItem('Pharmacy', (Role.ADMIN, Role.PHARMACIST), url_name='pharmacy:medicine-list',
            active_names=('medicine-list', 'medicine-detail', 'medicine-new', 'medicine-edit', 'prescriptions', 'prescription')),
    NavItem('Billing', (Role.ADMIN, Role.RECEPTIONIST), url_name='billing:invoice-list',
            active_names=('invoice-list', 'invoice-detail', 'invoice-new')),
    NavItem('Emergency', (Role.ADMIN, Role.RECEPTIONIST, Role.DOCTOR), url_name='emergency:case-queue',
            active_names=('case-queue', 'case-list', 'case-new', 'case-detail')),
    NavItem('Reports', (Role.ADMIN,), url_name='dashboard:reports', active_names=('reports',)),
]


TITLES = {'dr', 'mr', 'mrs', 'ms', 'prof'}


def initials(user):
    """Two letters for the avatar: from the full name (leaving out a title such as "Dr."), otherwise from the username."""
    words = [w for w in (user.get_full_name() or user.username).replace('.', ' ').split() if w.lower() not in TITLES]
    letters = ''.join(word[0] for word in words[:2]) or user.username[:1]
    return letters.upper()


def nav_for(user, current_url_name=''):
    items = []
    for item in NAV_ITEMS:
        if user.role not in item.roles:
            continue
        if item.label == 'Home':
            url = reverse('dashboard:overview') if user.role == Role.ADMIN else reverse('welcome')
        else:
            url = reverse(item.url_name) if item.url_name else ''
        items.append({'label': item.label, 'url': url, 'available': bool(url), 'active': current_url_name in item.active_names})
    return items
