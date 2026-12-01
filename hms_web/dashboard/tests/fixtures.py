"""The notebook's hand-counted test data (section 13), rebuilt with Django models.

The expected numbers in the tests were counted by hand from this data in the notebook, so if the Django
calculations give the same answers, the port is faithful. "Today" is fixed so the tests never go stale.

Everything is fictional. Dates in 2030 are far away from TODAY on purpose, so that the one appointment
that is dated "today" never falls inside a 2030 report range.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment
from billing.models import Invoice, InvoiceItem, Payment
from doctors.models import Doctor
from emergency.models import EmergencyCase
from inpatient.models import Admission, Bed
from patients.models import Patient
from pharmacy.models import Medicine, StockMovement

TODAY = date(2031, 6, 15)


def at(day, hour=0, minute=0):
    return timezone.make_aware(datetime(day.year, day.month, day.day, hour, minute))


def make_doctor(name, status='Active', **extra):
    fields = dict(name=name, specialization='General', contact='03001110001', fee=Decimal('1000'),
                  working_days=['Mon'], time_slots=['09:00'], status=status)
    fields.update(extra)
    return Doctor.objects.create(**fields)


def make_patient(name, registered, status='Active'):
    return Patient.objects.create(name=name, age=30, gender='Male', blood_group='O+', contact='03001234567',
                                  registration_date=registered, status=status)


def make_appointment(patient, doctor, day, slot, status):
    hour, minute = (int(part) for part in slot.split(':'))
    return Appointment.objects.create(patient=patient, doctor=doctor, date=day, slot=time(hour, minute), status=status)


def make_invoice(patient, day, kind, amount, source=''):
    invoice = Invoice.objects.create(patient=patient, date=day, subtotal=Decimal(amount), total=Decimal(amount))
    InvoiceItem.objects.create(invoice=invoice, charge_type=kind, description=kind, unit_price=Decimal(amount),
                               amount=Decimal(amount), source=source)
    return invoice


def make_payment(invoice, amount, day):
    return Payment.objects.create(invoice=invoice, amount=Decimal(amount), method='Cash', date=day)


def build_notebook_dataset():
    """Counted by hand:
    7 logins (6 staff, 4 active) | 4 patients (3 active) | 3 doctors (2 active) | 8 appointments |
    3 admissions (2 current) | 5 beds | 4 medicines | 3 invoices | 3 payments | 3 emergency cases.
    """
    d = {}
    # Doctors: D001, D002 active; D003 inactive
    d['d1'], d['d2'], d['d3'] = make_doctor('Dr. One'), make_doctor('Dr. Two'), make_doctor('Dr. Three', status='Inactive')
    # Patients: P001..P004, the last one archived. Registration dates are what the reports count.
    d['p1'] = make_patient('Ali Khan', date(2030, 1, 5))
    d['p2'] = make_patient('Sara Ahmed', date(2030, 1, 15))
    d['p3'] = make_patient('Omar Raza', date(2030, 2, 1))
    d['p4'] = make_patient('Hina Baig', date(2030, 1, 31), status='Archived')

    # Logins: 7 in all. Staff = everyone but the Patient; active = admin, drsmith, reception1, pharma1.
    User.objects.create_user('admin', password='x', role='Admin')
    User.objects.create_user('drsmith', password='x', role='Doctor', doctor=d['d1'])
    User.objects.create_user('reception1', password='x', role='Receptionist')
    User.objects.create_user('pharma1', password='x', role='Pharmacist')
    User.objects.create_user('patient1', password='x', role='Patient', patient=d['p1'])
    User.objects.create_user('olduser', password='x', role='Receptionist', is_active=False)
    User.objects.create_user('lockeduser', password='x', role='Doctor', doctor=d['d2'], is_active=False)

    # Appointments A001..A008: Booked 3 (A001, A006, A008), Checked-in 1 (A007), Completed 2 (A002, A004),
    # Cancelled 1 (A003), No-show 1 (A005). A008 is today.
    d['a'] = [
        make_appointment(d['p1'], d['d1'], date(2030, 1, 10), '09:00', 'Booked'),
        make_appointment(d['p2'], d['d1'], date(2030, 1, 10), '09:30', 'Completed'),
        make_appointment(d['p3'], d['d2'], date(2030, 1, 10), '09:00', 'Cancelled'),
        make_appointment(d['p1'], d['d2'], date(2030, 1, 11), '10:00', 'Completed'),
        make_appointment(d['p2'], d['d2'], date(2030, 1, 11), '10:30', 'No-show'),
        make_appointment(d['p3'], d['d1'], date(2030, 2, 1), '09:00', 'Booked'),
        make_appointment(d['p1'], d['d1'], date(2030, 1, 31), '09:00', 'Checked-in'),
        make_appointment(d['p2'], d['d2'], TODAY, '09:00', 'Booked'),
    ]

    # Beds: B101 and B105 occupied, B102 and B103 available, B104 under maintenance
    for bed_id, status in (('B101', 'Occupied'), ('B102', 'Available'), ('B103', 'Available'), ('B104', 'Maintenance'), ('B105', 'Occupied')):
        d[bed_id] = Bed.objects.create(bed_id=bed_id, ward='General', room='1', bed_type='General', status=status)
    # Admissions: AD001 and AD003 are current; AD002 was discharged on 2030-01-12 after 7 days
    Admission.objects.create(patient=d['p1'], bed=d['B101'], doctor=d['d1'], admission_date=date(2030, 1, 10), reason='x', daily_rate=2000)
    Admission.objects.create(patient=d['p3'], bed=d['B102'], doctor=d['d1'], admission_date=date(2030, 1, 5), reason='x', daily_rate=2000,
                             status='Discharged', discharge_date=date(2030, 1, 12), room_days=7, room_charge=14000)
    Admission.objects.create(patient=d['p2'], bed=d['B105'], doctor=d['d1'], admission_date=date(2030, 2, 1), reason='x', daily_rate=2000)

    # Medicines: low stock (below 10) = M001 and M003; expired = M002 and M003; expiring within 30 days = M004
    for quantity, expiry in ((5, TODAY + timedelta(days=365)), (50, TODAY - timedelta(days=10)),
                             (0, TODAY - timedelta(days=10)), (100, TODAY + timedelta(days=10))):
        Medicine.objects.create(name='Medicine', category='x', price=1, quantity=quantity, expiry_date=expiry)
    medicine = Medicine.objects.get(medicine_id='M001')
    # Movements: three issues (3, 2 and 5 units) and one stock-in, which is not an issue
    for kind, quantity, day in (('Issue', 3, date(2030, 1, 10)), ('Issue', 2, date(2030, 1, 20)),
                                ('Stock in', 100, date(2030, 1, 10)), ('Issue', 5, date(2030, 2, 1))):
        StockMovement.objects.create(medicine=medicine, kind=kind, quantity=quantity, balance_after=0, unit_price=1, date=day)

    # Invoices: 1000 + 500 + 300 = 1800 invoiced. Payments: 400 + 200 + 300 = 900 received. Outstanding 900.
    d['inv1'] = make_invoice(d['p1'], date(2030, 1, 10), 'Consultation', 1000)
    d['inv2'] = make_invoice(d['p1'], date(2030, 1, 20), 'Room', 500)
    d['inv3'] = make_invoice(d['p1'], date(2030, 2, 5), 'Medicine', 300)
    make_payment(d['inv1'], 400, date(2030, 1, 10))
    make_payment(d['inv1'], 200, date(2030, 1, 31))
    make_payment(d['inv3'], 300, date(2030, 2, 5))

    # Emergency: E001 Critical waiting, E002 High closed (arrived 23:59, still on the 10th), E003 Low in treatment
    for priority, arrival, status in (('Critical', at(date(2030, 1, 10), 8, 0), 'Waiting'),
                                      ('High', at(date(2030, 1, 10), 23, 59), 'Closed'),
                                      ('Low', at(date(2030, 2, 1), 0, 0), 'In Treatment')):
        EmergencyCase.objects.create(patient_name='Someone', reason='x', priority=priority, arrival_time=arrival, status=status)
    return d
