"""The demo data must obey the same rules the notebook's tests checked, so the dashboard can trust it."""
import io
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.core.management import call_command
from django.db.models import Count, DecimalField, Sum
from django.db.models.functions import Coalesce
from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment
from billing.models import Invoice, InvoiceItem, Payment
from clinical.models import Prescription, PrescriptionItem, VisitRecord
from core.constants import EXPIRY_WARNING_DAYS, LOW_STOCK_THRESHOLD
from doctors.models import Doctor
from emergency.models import QUEUE_STATUSES, EmergencyCase
from inpatient.models import Admission, Bed
from patients.models import Patient
from pharmacy.models import Medicine, StockMovement

ZERO = Decimal('0.00')


def seed(*args):
    call_command('seed_demo', *args, stdout=io.StringIO())


class SeedDataTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        cls.today = timezone.localdate()

    # ---------------------------------------------------------------- volume and logins

    def test_expected_volume(self):
        self.assertEqual(Patient.objects.count(), 45)
        self.assertEqual(Doctor.objects.count(), 8)
        self.assertEqual(Bed.objects.count(), 24)
        self.assertEqual(Medicine.objects.count(), 28)
        self.assertGreater(Appointment.objects.count(), 800)
        self.assertGreater(Invoice.objects.count(), 400)
        self.assertGreater(Payment.objects.count(), 400)

    def test_demo_logins_work_and_have_the_right_roles(self):
        expected = {'admin': 'Admin', 'drsmith': 'Doctor', 'reception1': 'Receptionist', 'pharma1': 'Pharmacist', 'patient1': 'Patient'}
        passwords = {'admin': 'admin123', 'drsmith': 'doc123', 'reception1': 'rec123', 'pharma1': 'pharm123', 'patient1': 'pat123'}
        for username, role in expected.items():
            self.assertTrue(self.client.login(username=username, password=passwords[username]), username)
            self.assertEqual(User.objects.get(username=username).role, role)
            self.client.logout()

    def test_the_inactive_demo_account_cannot_log_in(self):
        self.assertFalse(self.client.login(username='olduser', password='old123'))

    def test_logins_are_linked_to_their_profiles(self):
        self.assertEqual(User.objects.get(username='drsmith').doctor.doctor_id, 'D001')
        self.assertEqual(User.objects.get(username='patient1').patient.patient_id, 'P001')

    # ----------------------------------------------------------------- people and visits

    def test_two_patients_are_archived_and_have_no_appointments(self):
        archived = Patient.objects.filter(status='Archived')
        self.assertEqual(archived.count(), 2)
        self.assertFalse(Appointment.objects.filter(patient__in=archived).exists())

    def test_the_inactive_doctor_stopped_taking_appointments(self):
        inactive = Doctor.objects.get(status='Inactive')
        self.assertEqual(inactive.doctor_id, 'D003')
        self.assertFalse(Appointment.objects.filter(doctor=inactive, date__gt=self.today - timedelta(days=40)).exists())

    def test_every_status_appears_and_none_is_inconsistent_with_its_date(self):
        statuses = set(Appointment.objects.values_list('status', flat=True))
        # Checked-in only exists for today's patients, so it depends on the time of day
        self.assertTrue({'Booked', 'Completed', 'Cancelled', 'No-show'} <= statuses)
        self.assertFalse(Appointment.objects.filter(date__lt=self.today, status__in=['Booked', 'Checked-in']).exists())
        self.assertFalse(Appointment.objects.filter(date__gt=self.today, status__in=['Completed', 'Checked-in', 'No-show']).exists())

    def test_patients_are_never_booked_before_they_were_registered(self):
        early = [a for a in Appointment.objects.select_related('patient') if a.date < a.patient.registration_date]
        self.assertEqual(early, [])

    def test_a_visit_record_matches_its_appointment(self):
        for record in VisitRecord.objects.select_related('appointment'):
            self.assertEqual(record.appointment.patient_id, record.patient_id)
            self.assertEqual(record.appointment.doctor_id, record.doctor_id)
            self.assertEqual(record.appointment.date, record.visit_date)

    def test_completed_records_are_complete_and_drafts_belong_to_checked_in_patients(self):
        for record in VisitRecord.objects.select_related('appointment'):
            if record.status == 'Completed':
                self.assertTrue(record.diagnosis and record.treatment_plan and record.symptoms)
                self.assertEqual(record.appointment.status, 'Completed')
            else:
                self.assertEqual(record.appointment.status, 'Checked-in')

    def test_prescriptions_only_belong_to_completed_visits_and_have_complete_lines(self):
        self.assertFalse(Prescription.objects.exclude(record__status='Completed').exists())
        for item in PrescriptionItem.objects.all():
            self.assertTrue(item.medicine and item.dosage and item.frequency and item.duration)

    # --------------------------------------------------------------- beds and admissions

    def test_occupied_beds_match_current_admissions(self):
        current = Admission.objects.filter(status='Admitted')
        self.assertEqual(Bed.objects.filter(status='Occupied').count(), current.count())
        self.assertEqual(set(Bed.objects.filter(status='Occupied').values_list('pk', flat=True)),
                         set(current.values_list('bed_id', flat=True)))
        self.assertGreaterEqual(current.count(), 5)

    def test_exactly_one_bed_is_under_maintenance_and_it_is_empty(self):
        bed = Bed.objects.get(status='Maintenance')
        self.assertEqual(bed.bed_id, 'B110')
        self.assertFalse(Admission.objects.filter(bed=bed, status='Admitted').exists())

    def test_discharged_stays_have_days_and_charges_calculated_the_notebook_way(self):
        discharged = Admission.objects.filter(status='Discharged')
        self.assertGreater(discharged.count(), 20)
        for admission in discharged:
            days = max(1, (admission.discharge_date - admission.admission_date).days)
            self.assertEqual(admission.room_days, days)
            self.assertEqual(admission.room_charge, admission.daily_rate * days)
            self.assertLess(admission.discharge_date, self.today + timedelta(days=1))

    def test_stays_never_overlap_for_the_same_bed_or_patient(self):
        for key in ('bed_id', 'patient_id'):
            stays = defaultdict(list)
            for admission in Admission.objects.all():
                end = admission.discharge_date or (self.today + timedelta(days=1000))
                stays[getattr(admission, key)].append((admission.admission_date, end))
            for intervals in stays.values():
                intervals.sort()
                for (_, first_end), (second_start, _) in zip(intervals, intervals[1:]):
                    self.assertLessEqual(first_end, second_start)

    # -------------------------------------------------------------------------- pharmacy

    def test_stock_always_adds_up_from_the_movements(self):
        for medicine in Medicine.objects.all():
            movements = list(medicine.movements.order_by('date', 'movement_id'))
            total = sum(-m.quantity if m.kind == 'Issue' else m.quantity for m in movements)
            self.assertEqual(total, medicine.quantity, medicine.medicine_id)
            self.assertEqual(movements[-1].balance_after, medicine.quantity)

    def test_the_running_balance_is_correct_and_never_negative(self):
        balances = defaultdict(int)
        for movement in StockMovement.objects.order_by('movement_id'):
            balances[movement.medicine_id] += -movement.quantity if movement.kind == 'Issue' else movement.quantity
            self.assertEqual(movement.balance_after, balances[movement.medicine_id])
            self.assertGreaterEqual(movement.balance_after, 0)

    def test_expired_medicine_was_never_issued_after_its_expiry(self):
        late = [m for m in StockMovement.objects.filter(kind='Issue').select_related('medicine') if m.date > m.medicine.expiry_date]
        self.assertEqual(late, [])

    def test_alerts_have_something_to_show(self):
        self.assertEqual(Medicine.objects.filter(quantity__lt=LOW_STOCK_THRESHOLD).count(), 3)
        self.assertEqual(Medicine.objects.filter(expiry_date__lt=self.today).count(), 2)
        soon = Medicine.objects.filter(expiry_date__gte=self.today, expiry_date__lte=self.today + timedelta(days=EXPIRY_WARNING_DAYS))
        self.assertEqual(soon.count(), 3)

    def test_every_prescription_issue_points_at_a_real_prescription_line(self):
        for movement in StockMovement.objects.filter(reference__startswith='RX'):
            code, line = movement.reference.split('#')
            self.assertTrue(PrescriptionItem.objects.filter(prescription__prescription_id=code, line=int(line)).exists(), movement.reference)

    def test_each_issue_matches_the_medicine_named_on_the_prescription_line(self):
        for movement in StockMovement.objects.filter(reference__startswith='RX').select_related('medicine'):
            code, line = movement.reference.split('#')
            item = PrescriptionItem.objects.get(prescription__prescription_id=code, line=int(line))
            self.assertEqual(item.medicine, movement.medicine.name)

    # --------------------------------------------------------------------------- billing

    def test_invoice_totals_match_their_charges(self):
        amounts = {row['invoice']: row['total'] for row in InvoiceItem.objects.values('invoice').annotate(total=Sum('amount'))}
        for invoice in Invoice.objects.all():
            self.assertEqual(invoice.subtotal, amounts[invoice.pk], invoice.invoice_id)
            self.assertEqual(invoice.total, invoice.subtotal - invoice.discount)

    def test_nobody_has_paid_more_than_an_invoice_total_and_payments_are_dated_sensibly(self):
        rows = Invoice.objects.annotate(paid_sum=Coalesce(Sum('payments__amount'), ZERO, output_field=DecimalField()))
        for invoice in rows:
            self.assertLessEqual(invoice.paid_sum, invoice.total, invoice.invoice_id)
        for payment in Payment.objects.select_related('invoice'):
            self.assertGreaterEqual(payment.date, payment.invoice.date)
            self.assertLessEqual(payment.date, self.today)

    def test_all_three_invoice_statuses_exist(self):
        statuses = {invoice.status for invoice in Invoice.objects.all()}
        self.assertEqual(statuses, {'Paid', 'Partially Paid', 'Unpaid'})

    def test_every_automatic_charge_is_billed_once_and_points_at_a_real_source(self):
        sources = list(InvoiceItem.objects.exclude(source='').values_list('source', flat=True))
        self.assertEqual(len(sources), len(set(sources)))
        for kind, model, field in (('appointment', Appointment, 'appointment_id'), ('admission', Admission, 'admission_id'),
                                   ('movement', StockMovement, 'movement_id')):
            codes = {s.split(':')[1] for s in sources if s.startswith(kind + ':')}
            self.assertGreater(len(codes), 0, kind)
            self.assertEqual(model.objects.filter(**{f'{field}__in': codes}).count(), len(codes), kind)

    def test_only_completed_appointments_and_discharged_stays_are_billed(self):
        for source in InvoiceItem.objects.filter(source__startswith='appointment:').values_list('source', flat=True):
            self.assertEqual(Appointment.objects.get(appointment_id=source.split(':')[1]).status, 'Completed')
        for source in InvoiceItem.objects.filter(source__startswith='admission:').values_list('source', flat=True):
            self.assertEqual(Admission.objects.get(admission_id=source.split(':')[1]).status, 'Discharged')

    def test_discounts_respect_the_cap(self):
        for invoice in Invoice.objects.filter(discount__gt=0):
            self.assertLessEqual(invoice.discount, invoice.subtotal * Decimal('0.20'))

    # ------------------------------------------------------------------------- emergency

    def test_the_emergency_queue_has_open_cases_in_every_active_status(self):
        open_cases = EmergencyCase.objects.filter(status__in=QUEUE_STATUSES)
        self.assertEqual(open_cases.count(), 6)
        self.assertEqual(set(open_cases.values_list('status', flat=True)), {'Waiting', 'Assigned', 'In Treatment'})
        self.assertTrue(EmergencyCase.objects.filter(status='Transferred', transfer_to='City Hospital').exists())

    def test_assigned_doctors_are_active_and_waiting_cases_have_none(self):
        for case in EmergencyCase.objects.select_related('doctor'):
            if case.status == 'Waiting':
                self.assertIsNone(case.doctor)
            else:
                self.assertEqual(case.doctor.status, 'Active')

    def test_walk_ins_and_registered_patients_both_exist(self):
        self.assertTrue(EmergencyCase.objects.filter(patient__isnull=True).exists())
        self.assertTrue(EmergencyCase.objects.filter(patient__isnull=False).exists())


class SeedCommandTests(TestCase):
    def test_running_it_twice_does_not_duplicate_anything(self):
        seed()
        before = (Patient.objects.count(), Appointment.objects.count(), Invoice.objects.count())
        output = io.StringIO()
        call_command('seed_demo', stdout=output)
        self.assertIn('already exists', output.getvalue())
        self.assertEqual(before, (Patient.objects.count(), Appointment.objects.count(), Invoice.objects.count()))

    def test_reset_recreates_the_same_data_for_the_same_seed(self):
        seed()
        first = list(Patient.objects.values_list('patient_id', 'name', 'contact'))
        first_counts = (Appointment.objects.count(), StockMovement.objects.count(), Admission.objects.count())
        seed('--reset')
        self.assertEqual(first, list(Patient.objects.values_list('patient_id', 'name', 'contact')))
        self.assertEqual(first_counts, (Appointment.objects.count(), StockMovement.objects.count(), Admission.objects.count()))
        self.assertEqual(User.objects.filter(username='admin').count(), 1)

    def test_a_different_seed_gives_different_data(self):
        seed()
        first = list(Patient.objects.values_list('name', flat=True))
        seed('--reset', '--seed', '7')
        self.assertNotEqual(first, list(Patient.objects.values_list('name', flat=True)))
