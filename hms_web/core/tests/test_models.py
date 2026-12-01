"""Business rules that the notebook enforced in Python are enforced here by the models and the database."""
from datetime import date, time, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from accounts.models import User
from appointments.models import Appointment
from billing.models import Invoice, InvoiceItem, Payment
from doctors.models import Doctor
from inpatient.models import Admission, Bed
from patients.models import Patient
from pharmacy.models import Medicine, StockMovement

TODAY = date(2030, 1, 7)


def make_patient(name='Ali Khan', **extra):
    fields = dict(name=name, age=30, gender='Male', blood_group='O+', contact='03001234567')
    fields.update(extra)
    return Patient.objects.create(**fields)


def make_doctor(name='Dr. Ayesha Malik', **extra):
    fields = dict(name=name, specialization='Cardiology', contact='03001110001', fee=Decimal('1500'),
                  working_days=['Mon', 'Wed'], time_slots=['09:00', '09:30'])
    fields.update(extra)
    return Doctor.objects.create(**fields)


def make_appointment(patient, doctor, slot=time(9, 0), status='Booked'):
    return Appointment.objects.create(patient=patient, doctor=doctor, date=TODAY, slot=slot, status=status)


def must_fail(test, action):
    """Run action and require that the database refuses it (inside its own savepoint)."""
    with test.assertRaises(IntegrityError):
        with transaction.atomic():
            action()


class CodeGenerationTests(TestCase):
    def test_codes_are_generated_in_order(self):
        self.assertEqual(make_patient('A').patient_id, 'P001')
        self.assertEqual(make_patient('B').patient_id, 'P002')
        self.assertEqual(make_doctor().doctor_id, 'D001')

    def test_a_given_code_is_kept_and_the_next_follows_it(self):
        make_patient('A', patient_id='P009')
        self.assertEqual(make_patient('B').patient_id, 'P010')

    def test_codes_keep_counting_past_999(self):
        make_patient('A', patient_id='P999')
        self.assertEqual(make_patient('B').patient_id, 'P1000')

    def test_each_model_uses_its_own_prefix_and_width(self):
        patient = make_patient()
        invoice = Invoice.objects.create(patient=patient, date=TODAY, subtotal=100, total=100)
        payment = Payment.objects.create(invoice=invoice, amount=10, method='Cash', date=TODAY)
        medicine = Medicine.objects.create(name='X', category='Y', price=1, expiry_date=TODAY)
        movement = StockMovement.objects.create(medicine=medicine, kind='Opening stock', quantity=5, balance_after=5,
                                                unit_price=1, date=TODAY)
        self.assertEqual((invoice.invoice_id, payment.payment_id), ('INV001', 'PAY001'))
        self.assertEqual((medicine.medicine_id, movement.movement_id), ('M001', 'MV0001'))


class PatientAndDoctorRuleTests(TestCase):
    def test_contact_must_be_10_to_15_digits(self):
        for bad in ('0300', '03001234567890123', '0300abc4567', ''):
            with self.assertRaises(ValidationError, msg=bad):
                Patient(name='A', age=30, gender='Male', blood_group='O+', contact=bad).full_clean(exclude=['patient_id'])
        Patient(name='A', age=30, gender='Male', blood_group='O+', contact='03001234567').full_clean(exclude=['patient_id'])

    def test_age_must_be_a_positive_number(self):
        with self.assertRaises(ValidationError):
            Patient(name='A', age=0, gender='Male', blood_group='O+', contact='03001234567').full_clean(exclude=['patient_id'])

    def test_gender_and_blood_group_must_be_approved_choices(self):
        with self.assertRaises(ValidationError):
            Patient(name='A', age=30, gender='Robot', blood_group='Z+', contact='03001234567').full_clean(exclude=['patient_id'])

    def test_doctor_fee_cannot_be_negative(self):
        must_fail(self, lambda: make_doctor(fee=Decimal('-1')))
        with self.assertRaises(ValidationError):
            Doctor(name='D', specialization='X', contact='03001110001', fee=Decimal('-1')).full_clean(exclude=['doctor_id'])

    def test_working_days_and_slots_are_checked(self):
        with self.assertRaises(ValidationError):
            Doctor(name='D', specialization='X', contact='03001110001', fee=1, working_days=['Funday']).full_clean(exclude=['doctor_id'])
        with self.assertRaises(ValidationError):
            Doctor(name='D', specialization='X', contact='03001110001', fee=1, time_slots=['25:99']).full_clean(exclude=['doctor_id'])

    def test_a_doctor_is_bookable_only_when_active_and_scheduled(self):
        self.assertTrue(make_doctor().is_bookable)
        self.assertFalse(make_doctor('Inactive', status='Inactive').is_bookable)
        self.assertFalse(make_doctor('No schedule', working_days=[], time_slots=[]).is_bookable)


class AppointmentRuleTests(TestCase):
    def setUp(self):
        self.patient, self.other_patient, self.doctor = make_patient('A'), make_patient('B'), make_doctor()

    def test_same_doctor_date_and_time_cannot_be_booked_twice(self):
        make_appointment(self.patient, self.doctor)
        must_fail(self, lambda: make_appointment(self.other_patient, self.doctor))

    def test_other_doctor_or_other_time_is_allowed(self):
        make_appointment(self.patient, self.doctor)
        make_appointment(self.other_patient, make_doctor('Dr. Two'))
        make_appointment(self.other_patient, self.doctor, slot=time(9, 30))
        self.assertEqual(Appointment.objects.count(), 3)

    def test_a_cancelled_or_no_show_appointment_frees_the_slot(self):
        for status in ('Cancelled', 'No-show'):
            old = make_appointment(self.patient, self.doctor, status=status)
            make_appointment(self.other_patient, self.doctor)          # allowed
            Appointment.objects.filter(status='Booked').delete()
            old.delete()

    def test_a_completed_appointment_keeps_its_slot(self):
        make_appointment(self.patient, self.doctor, status='Completed')
        must_fail(self, lambda: make_appointment(self.other_patient, self.doctor))


class AdmissionRuleTests(TestCase):
    def setUp(self):
        self.patient, self.other_patient, self.doctor = make_patient('A'), make_patient('B'), make_doctor()
        self.bed = Bed.objects.create(bed_id='B101', ward='General', room='101', bed_type='General')
        self.other_bed = Bed.objects.create(bed_id='B102', ward='General', room='101', bed_type='General')

    def admit(self, patient, bed, status='Admitted', start=TODAY, **extra):
        return Admission.objects.create(patient=patient, bed=bed, doctor=self.doctor, admission_date=start, reason='x',
                                        daily_rate=2000, status=status, **extra)

    def test_a_patient_cannot_have_two_active_admissions(self):
        self.admit(self.patient, self.bed)
        must_fail(self, lambda: self.admit(self.patient, self.other_bed))

    def test_an_occupied_bed_cannot_be_assigned_again(self):
        self.admit(self.patient, self.bed)
        must_fail(self, lambda: self.admit(self.other_patient, self.bed))

    def test_discharged_stays_do_not_block(self):
        self.admit(self.patient, self.bed, status='Discharged', discharge_date=TODAY + timedelta(days=2))
        self.admit(self.patient, self.bed)                 # same patient, same bed, a new stay
        self.assertEqual(Admission.objects.count(), 2)

    def test_discharge_cannot_be_before_admission(self):
        must_fail(self, lambda: self.admit(self.patient, self.bed, status='Discharged', discharge_date=TODAY - timedelta(days=1)))


class BillingRuleTests(TestCase):
    def setUp(self):
        self.patient = make_patient()

    def invoice(self, subtotal=1000, discount=0, total=None):
        return Invoice.objects.create(patient=self.patient, date=TODAY, subtotal=subtotal, discount=discount,
                                      total=subtotal - discount if total is None else total)

    def pay(self, invoice, amount):
        return Payment.objects.create(invoice=invoice, amount=amount, method='Cash', date=TODAY)

    def test_paid_balance_and_status_come_from_the_payments(self):
        invoice = self.invoice(2500)
        self.assertEqual((invoice.paid, invoice.balance, invoice.status), (Decimal('0.00'), Decimal('2500'), 'Unpaid'))
        self.pay(invoice, 1000)
        self.assertEqual((invoice.paid, invoice.balance, invoice.status), (Decimal('1000'), Decimal('1500'), 'Partially Paid'))
        self.pay(invoice, 1500)
        self.assertEqual((invoice.paid, invoice.balance, invoice.status), (Decimal('2500'), Decimal('0'), 'Paid'))

    def test_money_sums_are_exact_to_the_cent(self):
        # In floating point 0.1 + 0.7 is 0.7999999999999999, which would make this invoice look unpaid.
        invoice = self.invoice(Decimal('0.80'))
        self.pay(invoice, Decimal('0.70'))
        self.pay(invoice, Decimal('0.10'))
        self.assertEqual(str(invoice.paid), '0.80')
        self.assertEqual(str(invoice.balance), '0.00')
        self.assertEqual(invoice.status, 'Paid')

    def test_money_is_shown_with_two_decimal_places(self):
        invoice = self.invoice(Decimal('3096.80'))
        self.pay(invoice, Decimal('1548.40'))
        self.pay(invoice, Decimal('1548.40'))
        self.assertEqual(str(invoice.paid), '3096.80')

    def test_a_new_payment_changes_received_money_but_not_the_invoice_total(self):
        invoice = self.invoice(500)
        self.pay(invoice, 100)
        invoice.refresh_from_db()
        self.assertEqual(invoice.total, Decimal('500'))

    def test_a_zero_total_invoice_counts_as_paid(self):
        self.assertEqual(self.invoice(0).status, 'Paid')

    def test_discount_cannot_exceed_the_subtotal_or_be_negative(self):
        must_fail(self, lambda: self.invoice(100, discount=101, total=-1))
        must_fail(self, lambda: self.invoice(100, discount=-5, total=105))

    def test_total_must_equal_subtotal_minus_discount(self):
        must_fail(self, lambda: self.invoice(1000, discount=100, total=1000))

    def test_a_payment_must_be_positive(self):
        invoice = self.invoice()
        must_fail(self, lambda: self.pay(invoice, 0))
        must_fail(self, lambda: self.pay(invoice, -5))

    def test_charges_cannot_be_negative_and_quantity_is_at_least_one(self):
        invoice = self.invoice()
        must_fail(self, lambda: InvoiceItem.objects.create(invoice=invoice, charge_type='Other', description='x', quantity=1, unit_price=-1, amount=-1))
        must_fail(self, lambda: InvoiceItem.objects.create(invoice=invoice, charge_type='Other', description='x', quantity=0, unit_price=1, amount=0))

    def test_an_automatic_charge_can_be_billed_only_once(self):
        first, second = self.invoice(), self.invoice()
        InvoiceItem.objects.create(invoice=first, charge_type='Consultation', description='x', unit_price=100, amount=100, source='appointment:A001')
        must_fail(self, lambda: InvoiceItem.objects.create(invoice=second, charge_type='Consultation', description='x', unit_price=100, amount=100, source='appointment:A001'))

    def test_manual_charges_without_a_source_can_repeat(self):
        invoice = self.invoice()
        for _ in range(2):
            InvoiceItem.objects.create(invoice=invoice, charge_type='Laboratory', description='Blood test', unit_price=800, amount=800)
        self.assertEqual(invoice.items.count(), 2)


class PharmacyRuleTests(TestCase):
    def test_price_cannot_be_negative(self):
        must_fail(self, lambda: Medicine.objects.create(name='X', category='Y', price=Decimal('-1'), expiry_date=TODAY))

    def test_quantity_cannot_be_negative(self):
        must_fail(self, lambda: Medicine.objects.create(name='X', category='Y', price=1, quantity=-5, expiry_date=TODAY))

    def test_a_movement_quantity_must_be_positive(self):
        medicine = Medicine.objects.create(name='X', category='Y', price=1, expiry_date=TODAY)
        must_fail(self, lambda: StockMovement.objects.create(medicine=medicine, kind='Issue', quantity=0, balance_after=0, unit_price=1, date=TODAY))


class UserRoleLinkTests(TestCase):
    def test_a_doctor_login_needs_a_doctor_profile(self):
        must_fail(self, lambda: User.objects.create_user('d1', password='x', role='Doctor'))
        user = User.objects.create_user('d2', password='x', role='Doctor', doctor=make_doctor())
        self.assertEqual(user.doctor.doctor_id, 'D001')

    def test_a_patient_login_needs_a_patient_record(self):
        must_fail(self, lambda: User.objects.create_user('p1', password='x', role='Patient'))
        user = User.objects.create_user('p2', password='x', role='Patient', patient=make_patient())
        self.assertEqual(user.patient.patient_id, 'P001')

    def test_other_roles_cannot_carry_a_doctor_or_patient_link(self):
        must_fail(self, lambda: User.objects.create_user('a1', password='x', role='Admin', doctor=make_doctor()))
        must_fail(self, lambda: User.objects.create_user('r1', password='x', role='Receptionist', patient=make_patient()))

    def test_a_profile_can_have_only_one_login(self):
        doctor = make_doctor()
        User.objects.create_user('d1', password='x', role='Doctor', doctor=doctor)
        must_fail(self, lambda: User.objects.create_user('d2', password='x', role='Doctor', doctor=doctor))

    def test_staff_means_every_role_except_patient(self):
        self.assertTrue(User(role='Admin').is_staff_role)
        self.assertTrue(User(role='Pharmacist').is_staff_role)
        self.assertFalse(User(role='Patient').is_staff_role)
