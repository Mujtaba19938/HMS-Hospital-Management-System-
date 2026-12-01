from accounts.models import User
from dashboard.tests.fixtures import make_doctor, make_patient

PASSWORD = 'correct-horse-9'


def make_users():
    """One login per role, all with the same password. Returns {'Admin': user, 'Doctor': user, ...}."""
    from datetime import date
    doctor = make_doctor('Dr. Ayesha Malik')
    patient = make_patient('Ali Khan', date(2030, 1, 1))
    users = {
        'Admin': User.objects.create_user('admin', password=PASSWORD, role='Admin'),
        'Doctor': User.objects.create_user('drsmith', password=PASSWORD, role='Doctor', doctor=doctor, first_name='Dr. Ayesha', last_name='Malik'),
        'Receptionist': User.objects.create_user('reception1', password=PASSWORD, role='Receptionist'),
        'Pharmacist': User.objects.create_user('pharma1', password=PASSWORD, role='Pharmacist'),
        'Patient': User.objects.create_user('patient1', password=PASSWORD, role='Patient', patient=patient),
    }
    return users
