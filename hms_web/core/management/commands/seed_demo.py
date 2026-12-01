"""Fill the database with fictional demo data that follows the hospital's business rules.

    python manage.py seed_demo            # create demo data (does nothing if patients already exist)
    python manage.py seed_demo --reset    # wipe the hospital data and create it again

Dates are relative to today, so the dashboard always has recent activity. Running it with the
same --seed on the same day gives the same data. Fictional data only.
"""
import random
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment
from billing.models import Invoice, InvoiceItem, Payment
from clinical.models import Prescription, PrescriptionItem, VisitRecord
from core import demo_data as demo
from core.constants import WEEKDAYS
from doctors.models import Doctor
from emergency.models import EmergencyCase
from inpatient.models import Admission, Bed
from patients.models import Patient
from pharmacy.models import Medicine, StockMovement

CENT = Decimal('0.01')


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def wipe():
    """Delete hospital data in an order that respects the PROTECT links."""
    for model in (Payment, InvoiceItem, Invoice, StockMovement, PrescriptionItem, Prescription, VisitRecord,
                  Admission, EmergencyCase, Appointment, Bed, Medicine):
        model.objects.all().delete()
    User.objects.filter(username__in=demo.DEMO_USERS).delete()
    Patient.objects.all().delete()
    Doctor.objects.all().delete()


class Command(BaseCommand):
    help = 'Create fictional demo data (use --reset to wipe and recreate it).'

    def add_arguments(self, parser):
        parser.add_argument('--reset', action='store_true', help='Delete the hospital data first.')
        parser.add_argument('--seed', type=int, default=42, help='Random seed (same seed, same data).')

    def handle(self, *args, **options):
        if Patient.objects.exists() and not options['reset']:
            self.stdout.write('Demo data already exists. Use --reset to wipe and recreate it.')
            return
        with transaction.atomic():
            if options['reset']:
                wipe()
            Seeder(random.Random(options['seed']), timezone.now()).run()
        self.stdout.write(self.style.SUCCESS('Demo data created:'))
        for label, model in (('patients', Patient), ('doctors', Doctor), ('appointments', Appointment),
                             ('visit records', VisitRecord), ('prescriptions', Prescription), ('beds', Bed),
                             ('admissions', Admission), ('medicines', Medicine), ('stock movements', StockMovement),
                             ('invoices', Invoice), ('payments', Payment), ('emergency cases', EmergencyCase),
                             ('logins', User)):
            self.stdout.write(f'  {label:<16}{model.objects.count()}')
        self.stdout.write('Demo logins: admin/admin123, reception1/rec123, drsmith/doc123, pharma1/pharm123, patient1/pat123')


class Seeder:
    def __init__(self, rng, now):
        self.rng = rng
        self.now = now
        self.today = timezone.localdate(now)

    def run(self):
        self.make_doctors()
        self.make_patients()
        self.make_beds()
        self.make_medicines()
        self.make_appointments()
        self.make_visits()
        self.make_admissions()
        self.make_stock_movements()
        self.make_invoices_and_payments()
        self.make_emergency_cases()
        self.make_users()

    # ---------------------------------------------------------------- people

    def make_doctors(self):
        rng = self.rng
        doctors = []
        for i, (name, specialization, fee, days) in enumerate(demo.DOCTORS):
            doctors.append(Doctor(
                doctor_id=f'D{i + 1:03d}', name=name, specialization=specialization,
                contact=f'0300111{i + 1:04d}', fee=Decimal(fee), working_days=days.split(','),
                time_slots=sorted(rng.sample(demo.SLOT_POOL, rng.randint(7, 9))),
                status=Doctor.Status.INACTIVE if i == demo.INACTIVE_DOCTOR_INDEX else Doctor.Status.ACTIVE))
        Doctor.objects.bulk_create(doctors)
        self.doctors = list(Doctor.objects.order_by('doctor_id'))
        self.active_doctors = [d for d in self.doctors if d.status == Doctor.Status.ACTIVE]

    def make_patients(self):
        rng, today = self.rng, self.today
        people = [('Ali Khan', 'Male'), ('Sara Ahmed', 'Female'), ('Omar Raza', 'Male')]
        used_names = {name for name, _ in people}
        while len(people) < 45:
            gender = rng.choice(['Male', 'Female'])
            first = rng.choice(demo.FIRST_MALE if gender == 'Male' else demo.FIRST_FEMALE)
            name = f'{first} {rng.choice(demo.LAST_NAMES)}'
            if name not in used_names:
                used_names.add(name)
                people.append((name, gender))

        blood_groups = [value for value, _ in Patient.BloodGroup.choices]
        used_contacts = set()
        patients = []
        for i, (name, gender) in enumerate(people):
            while True:
                contact = f'03{rng.randint(0, 999999999):09d}'
                if contact not in used_contacts:
                    used_contacts.add(contact)
                    break
            if i < 3 or i >= 43:
                registered = today - timedelta(days=rng.randint(130, 260))   # long-standing patients
            else:
                registered = today - timedelta(days=rng.randint(2, 240))
            patients.append(Patient(
                patient_id=f'P{i + 1:03d}', name=name, age=rng.randint(2, 85), gender=gender,
                blood_group=rng.choice(blood_groups), contact=contact,
                address=f'House {rng.randint(1, 200)}, {rng.choice(demo.CITIES)}',
                emergency_contact=rng.choice(['', f'03{rng.randint(0, 999999999):09d}']),
                registration_date=registered,
                status=Patient.Status.ARCHIVED if i >= 43 else Patient.Status.ACTIVE))   # the last two are archived
        Patient.objects.bulk_create(patients)
        self.patients = list(Patient.objects.order_by('patient_id'))
        self.active_patients = [p for p in self.patients if p.status == Patient.Status.ACTIVE]

    # ------------------------------------------------------- beds and medicines

    def make_beds(self):
        layout = []
        for n in range(1, 11):                                   # 10 general beds in 5 rooms
            layout.append((f'B1{n:02d}', 'General Ward', str(100 + (n + 1) // 2), 'General'))
        for n in range(1, 5):                                    # 4 semi-private beds
            layout.append((f'B2{n:02d}', 'Semi-Private Wing', str(200 + (n + 1) // 2), 'Semi-Private'))
        for n in range(1, 7):                                    # 6 private rooms
            layout.append((f'B3{n:02d}', 'Private Wing', str(300 + n), 'Private'))
        for n in range(1, 5):                                    # 4 ICU beds
            layout.append((f'B4{n:02d}', 'ICU', str(400 + (n + 1) // 2), 'ICU'))
        Bed.objects.bulk_create([Bed(bed_id=b, ward=w, room=r, bed_type=t) for b, w, r, t in layout])
        self.beds = list(Bed.objects.order_by('bed_id'))

    def make_medicines(self):
        rng, today = self.rng, self.today
        medicines = []
        for i, (name, category, price) in enumerate(demo.MEDICINES):
            if i in demo.EXPIRED_MEDICINES:
                expiry = today - timedelta(days=rng.randint(3, 25))
            elif i in demo.SOON_EXPIRING_MEDICINES:
                expiry = today + timedelta(days=rng.randint(5, 28))
            else:
                expiry = today + timedelta(days=rng.randint(90, 700))
            medicines.append(Medicine(medicine_id=f'M{i + 1:03d}', name=name, category=category, price=money(price),
                                      quantity=0, expiry_date=expiry, supplier=rng.choice(demo.SUPPLIERS)))
        Medicine.objects.bulk_create(medicines)
        self.medicines = list(Medicine.objects.order_by('medicine_id'))    # same order as demo.MEDICINES

    # ------------------------------------------------------------ appointments

    def appointment_status(self, offset, slot_text):
        rng = self.rng
        if offset < 0:
            roll = rng.random()
            if roll < 0.74:
                return Appointment.Status.COMPLETED
            return Appointment.Status.CANCELLED if roll < 0.84 else Appointment.Status.NO_SHOW
        if offset > 0:
            return Appointment.Status.BOOKED if rng.random() < 0.9 else Appointment.Status.CANCELLED
        local_now = timezone.localtime(self.now)
        now_minutes = local_now.hour * 60 + local_now.minute
        hour, minute = (int(part) for part in slot_text.split(':'))
        slot_minutes = hour * 60 + minute
        if slot_minutes < now_minutes - 30:
            return Appointment.Status.COMPLETED if rng.random() < 0.85 else Appointment.Status.NO_SHOW
        if slot_minutes <= now_minutes + 30:
            return Appointment.Status.CHECKED_IN
        return Appointment.Status.BOOKED

    def make_appointments(self):
        rng, today = self.rng, self.today
        appointments = []
        counter = 0
        for offset in range(-120, 15):
            day = today + timedelta(days=offset)
            day_name = WEEKDAYS[day.weekday()]
            pool = [p for p in self.active_patients if p.registration_date <= day]
            for doctor in self.doctors:
                if day_name not in doctor.working_days or not pool:
                    continue
                if doctor.status == Doctor.Status.INACTIVE and offset > -40:
                    continue                                       # the inactive doctor stopped 40 days ago
                count = min(rng.randint(1, 3), len(doctor.time_slots))
                for slot_text in sorted(rng.sample(doctor.time_slots, count)):
                    counter += 1
                    hour, minute = (int(part) for part in slot_text.split(':'))
                    status = self.appointment_status(offset, slot_text)
                    appointments.append(Appointment(
                        appointment_id=f'A{counter:03d}', patient=rng.choice(pool), doctor=doctor, date=day,
                        slot=time(hour, minute), status=status,
                        history=[f'Booked for {day} {slot_text}'] + ([] if status == 'Booked' else [f'Status changed to {status}'])))
        self.appointments = Appointment.objects.bulk_create(appointments)

    # ----------------------------------------------------- visits and prescriptions

    def make_visits(self):
        rng = self.rng
        records = []
        for appointment in self.appointments:
            if appointment.status == Appointment.Status.COMPLETED and rng.random() < 0.93:
                completed = True
            elif appointment.status == Appointment.Status.CHECKED_IN:
                completed = False                                    # today's patient is being seen: a Draft
            else:
                continue
            record = VisitRecord(
                record_id=f'R{len(records) + 1:03d}', patient=appointment.patient, doctor=appointment.doctor,
                appointment=appointment, visit_date=appointment.date, symptoms=rng.choice(demo.SYMPTOMS),
                status=VisitRecord.Status.COMPLETED if completed else VisitRecord.Status.DRAFT)
            if completed:
                record.observations = 'Vitals checked.'
                record.diagnosis = rng.choice(demo.DIAGNOSES)
                record.treatment_plan = rng.choice(demo.TREATMENTS)
                record.follow_up = rng.choice(['', 'Review in 2 weeks', 'Review if symptoms persist'])
            records.append(record)
        self.records = VisitRecord.objects.bulk_create(records)

        prescriptions = [Prescription(prescription_id=f'RX{n:03d}', record=record)
                         for n, record in enumerate(
                             (r for r in self.records if r.status == VisitRecord.Status.COMPLETED and rng.random() < 0.65), start=1)]
        Prescription.objects.bulk_create(prescriptions)

        items = []
        self.rx_items = []         # remembered so that medicines can be issued and billed later
        for prescription in prescriptions:
            record = prescription.record
            for line, index in enumerate(rng.sample(range(len(demo.MEDICINES)), rng.choice([1, 2, 2, 3])), start=1):
                items.append(PrescriptionItem(
                    prescription=prescription, line=line, medicine=demo.MEDICINES[index][0],
                    dosage=rng.choice(demo.DOSAGES), frequency=rng.choice(demo.FREQUENCIES),
                    duration=rng.choice(demo.DURATIONS), instructions=rng.choice(demo.INSTRUCTIONS)))
                self.rx_items.append({'code': prescription.prescription_id, 'line': line, 'med_index': index,
                                      'date': record.visit_date, 'record': record})
        PrescriptionItem.objects.bulk_create(items)

    # -------------------------------------------------------------- admissions

    def make_admissions(self):
        rng, today = self.rng, self.today
        far_future = today + timedelta(days=1000)
        maintenance_bed = self.beds_by_id('B110')
        usable_beds = [b for b in self.beds if b is not maintenance_bed]
        bed_busy = defaultdict(list)           # bed pk -> list of (start, end) stays, end not included
        patient_busy = defaultdict(list)
        doctors = self.active_doctors

        def is_free(stays, start, end):
            return all(end <= s or start >= e for s, e in stays)

        planned = []                           # (start, end or None, patient, bed, doctor, reason)

        def plan(start, end, ongoing):
            for _ in range(60):
                patient = rng.choice(self.active_patients)
                bed = rng.choice(usable_beds)
                check_end = far_future if ongoing else end
                if (patient.registration_date <= start and is_free(patient_busy[patient.pk], start, check_end)
                        and is_free(bed_busy[bed.pk], start, check_end)):
                    patient_busy[patient.pk].append((start, check_end))
                    bed_busy[bed.pk].append((start, check_end))
                    planned.append((start, None if ongoing else end, patient, bed,
                                    rng.choice(doctors), rng.choice(demo.ADMISSION_REASONS)))
                    return

        for _ in range(34):                    # past stays, all discharged
            start_offset = rng.randint(-118, -4)
            end_offset = start_offset + rng.randint(1, 9)
            plan(today + timedelta(days=start_offset), today + timedelta(days=min(end_offset, -1)), ongoing=False)
        for _ in range(7):                     # patients in hospital now
            plan(today + timedelta(days=rng.randint(-8, -1)), None, ongoing=True)

        planned.sort(key=lambda row: row[0])
        admissions = []
        for number, (start, end, patient, bed, doctor, reason) in enumerate(planned, start=1):
            rate = money(demo.BED_RATES[bed.bed_type])
            admission = Admission(
                admission_id=f'AD{number:03d}', patient=patient, bed=bed, doctor=doctor, admission_date=start,
                reason=reason, daily_rate=rate)
            if end is None:
                admission.status = Admission.Status.ADMITTED
                bed.status = Bed.Status.OCCUPIED
            else:
                days = max(1, (end - start).days)
                admission.status = Admission.Status.DISCHARGED
                admission.discharge_date = end
                admission.room_days = days
                admission.room_charge = money(rate * days)
            admissions.append(admission)
        maintenance_bed.status = Bed.Status.MAINTENANCE
        Bed.objects.bulk_update(self.beds, ['status'])
        self.admissions = Admission.objects.bulk_create(admissions)

    def beds_by_id(self, bed_id):
        return next(b for b in self.beds if b.bed_id == bed_id)

    # ---------------------------------------------------------- stock movements

    def make_stock_movements(self):
        rng, today = self.rng, self.today
        medicines = self.medicines
        opening_date = today - timedelta(days=130)
        Kind = StockMovement.Kind
        order = {Kind.OPENING: 0, Kind.STOCK_IN: 1, Kind.ISSUE: 2}

        events = []                            # (date, order, medicine index, kind, quantity, reference)
        for index, medicine in enumerate(medicines):
            low = index in demo.LOW_STOCK_TARGETS
            # Normal medicines are well stocked (supply is far above what the demo sells); only the
            # few listed in LOW_STOCK_TARGETS start small so that they end low on purpose.
            events.append((opening_date, 0, index, Kind.OPENING, rng.randint(20, 60) if low else rng.randint(400, 900), 'Initial stock'))
            last_restock_day = min(today - timedelta(days=5), medicine.expiry_date - timedelta(days=1))
            if not low:
                for _ in range(rng.randint(2, 4)):
                    span = (last_restock_day - (opening_date + timedelta(days=10))).days
                    if span > 0:
                        day = opening_date + timedelta(days=10 + rng.randint(0, span))
                        events.append((day, 1, index, Kind.STOCK_IN, rng.randint(150, 400), 'Restock'))
        for item in self.rx_items:             # most prescription lines are dispensed
            if rng.random() < 0.8:
                events.append((item['date'], 2, item['med_index'], Kind.ISSUE, rng.randint(5, 30), f"{item['code']}#{item['line']}"))
        for _ in range(70):                    # over-the-counter sales
            events.append((today - timedelta(days=rng.randint(0, 119)), 2, rng.randrange(len(medicines)), Kind.ISSUE,
                           rng.randint(1, 8), 'SALE'))
        events.sort(key=lambda e: (e[0], e[1], e[2]))

        balance = [0] * len(medicines)
        movements = []

        def add(day, index, kind, quantity, reference):
            if kind == Kind.ISSUE:
                if day > medicines[index].expiry_date or quantity > balance[index]:
                    return False               # never issue expired medicine or more than we have
                balance[index] -= quantity
            else:
                balance[index] += quantity
            movements.append(StockMovement(
                medicine=medicines[index], kind=kind, quantity=quantity, balance_after=balance[index],
                unit_price=medicines[index].price, date=day, reference=reference))
            return True

        for day, _, index, kind, quantity, reference in events:
            add(day, index, kind, quantity, reference)
        for index, target in demo.LOW_STOCK_TARGETS.items():    # leave a few medicines low or out of stock
            if balance[index] > target:
                add(today, index, Kind.ISSUE, balance[index] - target, 'SALE')

        for number, movement in enumerate(movements, start=1):
            movement.movement_id = f'MV{number:04d}'
        StockMovement.objects.bulk_create(movements)
        for index, medicine in enumerate(medicines):
            medicine.quantity = balance[index]
        Medicine.objects.bulk_update(medicines, ['quantity'])
        self.movement_by_ref = {m.reference: m for m in movements if m.reference.startswith('RX')}

    # --------------------------------------------------------- invoices and payments

    def make_invoices_and_payments(self):
        rng, today = self.rng, self.today
        Charge = InvoiceItem.ChargeType

        lines_by_record = defaultdict(list)
        for item in self.rx_items:
            lines_by_record[item['record'].pk].append(item)
        visit_by_appointment = {r.appointment_id: r for r in self.records if r.status == VisitRecord.Status.COMPLETED}

        specs = []                             # (date, patient, items)
        for appointment in self.appointments:
            record = visit_by_appointment.get(appointment.pk)
            if appointment.status != Appointment.Status.COMPLETED or record is None or rng.random() > 0.9:
                continue
            items = [{'charge_type': Charge.CONSULTATION, 'description': f'Consultation with {appointment.doctor.name} on {appointment.date}',
                      'quantity': 1, 'unit_price': appointment.doctor.fee, 'source': f'appointment:{appointment.appointment_id}'}]
            for item in lines_by_record.get(record.pk, []):
                movement = self.movement_by_ref.get(f"{item['code']}#{item['line']}")
                if movement:
                    items.append({'charge_type': Charge.MEDICINE, 'description': demo.MEDICINES[item['med_index']][0],
                                  'quantity': movement.quantity, 'unit_price': movement.unit_price,
                                  'source': f'movement:{movement.movement_id}'})
            specs.append((appointment.date, appointment.patient, items))
        for admission in self.admissions:
            if admission.status == Admission.Status.DISCHARGED:
                specs.append((admission.discharge_date, admission.patient, [{
                    'charge_type': Charge.ROOM,
                    'description': f'Room, bed {admission.bed.bed_id} ({admission.admission_date} to {admission.discharge_date})',
                    'quantity': admission.room_days, 'unit_price': admission.daily_rate,
                    'source': f'admission:{admission.admission_id}'}]))
        specs.sort(key=lambda s: (s[0], s[1].patient_id))

        invoices, item_rows, payment_plans = [], [], []
        for number, (day, patient, items) in enumerate(specs, start=1):
            subtotal = money(sum(money(i['quantity'] * i['unit_price']) for i in items))
            discount = money(subtotal * Decimal('0.10')) if subtotal >= 1000 and rng.random() < 0.07 else money(0)
            invoice = Invoice(invoice_id=f'INV{number:03d}', patient=patient, date=day, subtotal=subtotal,
                              discount=discount, total=subtotal - discount)
            invoices.append(invoice)
            item_rows.append((invoice, items))
            payment_plans.append((invoice, self.plan_payments(day, invoice.total)))
        Invoice.objects.bulk_create(invoices)
        InvoiceItem.objects.bulk_create([
            InvoiceItem(invoice=invoice, charge_type=i['charge_type'], description=i['description'], quantity=i['quantity'],
                        unit_price=money(i['unit_price']), amount=money(i['quantity'] * i['unit_price']), source=i['source'])
            for invoice, items in item_rows for i in items])

        payments = [Payment(invoice=invoice, amount=amount, method=method, date=pay_day)
                    for invoice, plan in payment_plans for amount, method, pay_day in plan]
        payments.sort(key=lambda p: (p.date, p.invoice.invoice_id))
        for number, payment in enumerate(payments, start=1):
            payment.payment_id = f'PAY{number:03d}'
        Payment.objects.bulk_create(payments)

    def plan_payments(self, invoice_date, total):
        """Return a list of (amount, method, date) that never adds up to more than the total."""
        rng, today = self.rng, self.today
        age = (today - invoice_date).days
        methods = ['Cash', 'Cash', 'Card', 'Card', 'Bank Transfer', 'Mobile Wallet']

        def pay_day():
            return min(today, invoice_date + timedelta(days=rng.randint(0, 6)))

        roll = rng.random()
        if roll < (0.72 if age > 14 else 0.45):                    # paid in full
            if rng.random() < 0.8 or total < 100:
                return [(total, rng.choice(methods), pay_day())]
            first = money(total * Decimal(rng.randint(40, 70)) / 100)
            return [(first, rng.choice(methods), pay_day()), (total - first, rng.choice(methods), min(today, invoice_date + timedelta(days=rng.randint(7, 20))))]
        if roll < (0.90 if age > 14 else 0.63):                    # partly paid
            first = money(total * Decimal(rng.randint(30, 70)) / 100)
            return [(first, rng.choice(methods), pay_day())]
        return []                                                   # not paid yet

    # ------------------------------------------------------------- emergency

    def make_emergency_cases(self):
        rng, now = self.rng, self.now
        Status = EmergencyCase.Status
        rows = []                              # (arrival, priority, status, doctor, transfer_to, patient or None)

        def person():
            if rng.random() < 0.4:
                patient = rng.choice(self.active_patients)
                return patient, patient.name
            return None, rng.choice(demo.WALK_IN_NAMES)

        for _ in range(14):                    # past cases, all closed
            arrival = now - timedelta(days=rng.randint(1, 60), hours=rng.randint(0, 23), minutes=rng.randint(0, 59))
            priority = rng.choices(['Critical', 'High', 'Medium', 'Low'], weights=[1, 3, 4, 3])[0]
            rows.append((arrival, priority, Status.CLOSED, rng.choice(self.active_doctors), '', *person()))
        rows.append((now - timedelta(days=1, hours=2), 'Critical', Status.TRANSFERRED, rng.choice(self.active_doctors), 'City Hospital', *person()))
        doctor = lambda: rng.choice(self.active_doctors)                      # noqa: E731
        rows += [                              # open cases right now
            (now - timedelta(minutes=45), 'Critical', Status.IN_TREATMENT, doctor(), '', *person()),
            (now - timedelta(minutes=25), 'Critical', Status.ASSIGNED, doctor(), '', *person()),
            (now - timedelta(minutes=15), 'High', Status.ASSIGNED, doctor(), '', *person()),
            (now - timedelta(minutes=35), 'High', Status.WAITING, None, '', *person()),
            (now - timedelta(minutes=50), 'Medium', Status.WAITING, None, '', *person()),
            (now - timedelta(minutes=70), 'Low', Status.WAITING, None, '', *person()),
        ]
        rows.sort(key=lambda r: r[0])
        cases = []
        for number, (arrival, priority, status, doc, transfer_to, patient, name) in enumerate(rows, start=1):
            cases.append(EmergencyCase(
                case_id=f'E{number:03d}', patient=patient, patient_name=name, reason=rng.choice(demo.EMERGENCY_REASONS),
                priority=priority, arrival_time=arrival, doctor=doc, status=status, transfer_to=transfer_to,
                history=[f'Registered as {priority}', f'Status: {status}']))
        EmergencyCase.objects.bulk_create(cases)

    # ----------------------------------------------------------------- logins

    def make_users(self):
        first_doctor = self.doctors[0]
        first_patient = self.patients[0]
        User.objects.create_user('admin', password='admin123', role=User.Role.ADMIN, first_name='Admin',
                                 is_staff=True, is_superuser=True)
        User.objects.create_user('drsmith', password='doc123', role=User.Role.DOCTOR, doctor=first_doctor, first_name='Dr. Smith')
        User.objects.create_user('reception1', password='rec123', role=User.Role.RECEPTIONIST, first_name='Reception')
        User.objects.create_user('pharma1', password='pharm123', role=User.Role.PHARMACIST, first_name='Pharmacy')
        User.objects.create_user('patient1', password='pat123', role=User.Role.PATIENT, patient=first_patient, first_name=first_patient.name)
        User.objects.create_user('olduser', password='old123', role=User.Role.RECEPTIONIST, is_active=False)
