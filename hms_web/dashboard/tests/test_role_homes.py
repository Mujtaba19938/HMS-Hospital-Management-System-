"""The role home pages at /welcome/ (the notebook's section 14 role dashboards), on the hand-counted dataset.

Today is 2031-06-15. drsmith is Dr. One (D001); patient1 is Ali Khan (P001). A008 (P002 with Dr. Two, Booked) is today.
Beds: 2 occupied, 2 available, 1 maintenance. Admissions AD001 (P001, bed B101) and AD003 are current.
Invoices: INV001 owes 400, INV002 owes 500, INV003 is paid. Medicines: low M001 and M003, expired M002 and M003,
expiring soon M004. Emergency: E001 Critical Waiting and E003 Low In Treatment are open, neither has a doctor.
"""
import re
from datetime import date, timedelta
from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from accounts.models import User
from clinical.models import Prescription, PrescriptionItem, VisitRecord
from dashboard.services import roles
from dashboard.tests.fixtures import TODAY, build_notebook_dataset, make_appointment, make_invoice, make_payment
from emergency import services as emergency
from emergency.models import EmergencyCase
from pharmacy.models import Medicine, StockMovement


def make_prescription(patient, doctor, day, medicines, status='Completed', diagnosis='Secret diagnosis'):
    record = VisitRecord.objects.create(patient=patient, doctor=doctor, visit_date=day, symptoms='Cough', diagnosis=diagnosis, status=status)
    rx = Prescription.objects.create(record=record)
    for line, name in enumerate(medicines, start=1):
        PrescriptionItem.objects.create(prescription=rx, line=line, medicine=name, dosage='1 tablet', frequency='Twice a day', duration='5 days')
    return rx


def dispense(rx, line):
    StockMovement.objects.create(medicine=Medicine.objects.get(medicine_id='M004'), kind='Issue', quantity=2, balance_after=0,
                                 unit_price=1, date=TODAY, reference=f'{rx.prescription_id}#{line}')


class RoleHomeTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()
        cls.users = {role: User.objects.get(username=name) for role, name in
                     (('Admin', 'admin'), ('Doctor', 'drsmith'), ('Receptionist', 'reception1'), ('Pharmacist', 'pharma1'), ('Patient', 'patient1'))}

    def setUp(self):
        patcher = patch('django.utils.timezone.localdate', return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def page(self, role):
        self.client.force_login(self.users[role])
        response = self.client.get('/welcome/')
        self.assertEqual(response.status_code, 200)
        return response.content.decode()


class DoctorHomeTests(RoleHomeTestCase):
    def test_only_the_doctors_own_appointments_and_cases(self):
        d1, d2 = self.data['d1'], self.data['d2']
        make_appointment(self.data['p1'], d1, TODAY, '10:00', 'Checked-in')
        make_appointment(self.data['p3'], d1, TODAY, '09:30', 'Booked')
        make_appointment(self.data['p1'], d1, TODAY + timedelta(days=3), '09:00', 'Booked')
        make_appointment(self.data['p1'], d1, TODAY + timedelta(days=8), '09:00', 'Booked')      # beyond 7 days
        make_appointment(self.data['p2'], d1, TODAY + timedelta(days=2), '09:00', 'Cancelled')   # not open
        emergency.assign_doctor(EmergencyCase.objects.get(case_id='E001'), d1)
        home = roles.doctor_home(d1, TODAY)
        self.assertEqual([a.slot.strftime('%H:%M') for a in home['today_list']], ['09:30', '10:00'])   # A008 belongs to Dr. Two
        self.assertEqual((home['today_total'], home['waiting'], home['still_to_come'], home['upcoming_total']), (2, 1, 1, 1))
        self.assertEqual([c.case_id for c in home['my_cases']], ['E001'])
        self.assertEqual(home['unassigned_cases'], 0)
        self.assertEqual(roles.doctor_home(d2, TODAY)['today_total'], 1)

    def test_drafts_and_recent_visits(self):
        d1 = self.data['d1']
        make_prescription(self.data['p1'], d1, date(2031, 6, 1), ['Paracetamol'], status='Draft')
        make_prescription(self.data['p2'], d1, date(2031, 6, 10), ['Amoxicillin'])
        make_prescription(self.data['p3'], self.data['d2'], date(2031, 6, 11), ['Other doctor'])
        home = roles.doctor_home(d1, TODAY)
        self.assertEqual((home['drafts_total'], [r.patient.name for r in home['recent_visits']]), (1, ['Sara Ahmed']))

    def test_the_page(self):
        make_appointment(self.data['p1'], self.data['d1'], TODAY, '10:00', 'Checked-in')
        html = self.page('Doctor')
        self.assertIn('Welcome,', html)
        self.assertIn('Your appointments today', html)
        self.assertIn('Ali Khan', html)
        self.assertRegex(html, r'Checked in, waiting for you</dt><dd>1</dd>')
        self.assertIn('href="/emergency/"', html)

    def test_a_missing_doctor_record_gives_a_message_not_a_crash(self):
        # The database already insists a Doctor login has a doctor record; this is the safety net.
        self.assertIn('not linked to a doctor record', roles.doctor_home(None, TODAY)['error'])


class ReceptionistHomeTests(RoleHomeTestCase):
    def test_the_front_desk_figures(self):
        make_appointment(self.data['p1'], self.data['d1'], TODAY, '10:00', 'Checked-in')
        home = roles.receptionist_home(TODAY)
        self.assertEqual((home['today_total'], home['to_arrive_total'], home['checked_in']), (2, 1, 1))
        self.assertEqual([a.appointment_id for a in home['to_arrive']], ['A008'])
        self.assertEqual((home['beds']['available'], home['beds']['usable'], home['current_admissions']), (2, 4, 2))
        self.assertEqual([r['invoice'].invoice_id for r in home['unpaid']], ['INV001', 'INV002'])
        self.assertEqual(home['outstanding'], 900)
        self.assertEqual([c.case_id for c in home['queue']], ['E001', 'E003'])
        self.assertEqual((home['queue_total'], home['waiting_cases']), (2, 1))

    def test_a_payment_moves_an_invoice_off_the_list(self):
        make_payment(self.data['inv2'], 500, TODAY)
        home = roles.receptionist_home(TODAY)
        self.assertEqual(([r['invoice'].invoice_id for r in home['unpaid']], home['outstanding']), (['INV001'], 400))

    def test_the_page(self):
        html = self.page('Receptionist')
        self.assertIn('Bills not fully paid</dt><dd>2 <small>Rs 900.00 owed</small>', html)
        self.assertIn('href="/billing/INV002/"', html)
        self.assertNotIn('href="/billing/INV003/"', html)
        self.assertIn('href="/emergency/new/"', html)


class PharmacistHomeTests(RoleHomeTestCase):
    def test_prescriptions_waiting_and_stock_alerts(self):
        first = make_prescription(self.data['p1'], self.data['d1'], date(2031, 6, 1), ['Paracetamol', 'Cough syrup'])
        done = make_prescription(self.data['p2'], self.data['d1'], date(2031, 6, 2), ['Amoxicillin'])
        make_prescription(self.data['p3'], self.data['d1'], date(2031, 6, 3), ['Draft only'], status='Draft')
        dispense(first, 1)
        dispense(done, 1)
        home = roles.pharmacist_home(TODAY)
        self.assertEqual((home['pending_total'], home['pending_lines']), (1, 1))
        self.assertEqual([item.medicine for item in home['pending'][0]['waiting']], ['Cough syrup'])
        self.assertEqual([m['medicine_id'] for m in home['low_stock']], ['M003', 'M001'])
        self.assertEqual(([m['medicine_id'] for m in home['expired']], [m['medicine_id'] for m in home['expiring_soon']]), (['M002', 'M003'], ['M004']))
        self.assertEqual((home['issued_today'], home['units_today']), (2, 4))

    def test_the_page(self):
        make_prescription(self.data['p1'], self.data['d1'], date(2031, 6, 1), ['Paracetamol'])
        html = self.page('Pharmacist')
        self.assertIn('Prescriptions to dispense</dt><dd>1 <small>1 line</small>', html)
        self.assertIn('href="/pharmacy/?show=low"', html)
        self.assertIn('href="/pharmacy/prescriptions/RX001/"', html)


class PatientPortalTests(RoleHomeTestCase):
    def test_only_their_own_records_and_never_the_diagnosis(self):
        p1 = self.data['p1']
        make_appointment(p1, self.data['d2'], TODAY + timedelta(days=1), '10:00', 'Booked')
        rx = make_prescription(p1, self.data['d1'], date(2031, 6, 1), ['Paracetamol', 'Cough syrup'])
        dispense(rx, 2)
        make_prescription(p1, self.data['d1'], date(2031, 6, 5), ['Unfinished'], status='Draft')
        make_prescription(self.data['p2'], self.data['d1'], date(2031, 6, 5), ['Someone else'])
        make_invoice(self.data['p2'], TODAY, 'Medicine', 999)
        home = roles.patient_portal(p1, TODAY)
        self.assertEqual(([a.date for a in home['upcoming']], home['past_total']), ([TODAY + timedelta(days=1)], 3))
        self.assertEqual([[(line['item'].medicine, line['dispensed']) for line in p['items']] for p in home['prescriptions']],
                         [[('Paracetamol', False), ('Cough syrup', True)]])
        self.assertEqual([b['invoice'].invoice_id for b in home['bills']], ['INV003', 'INV002', 'INV001'])
        self.assertEqual([b['state'] for b in home['bills']], ['Paid', 'Unpaid', 'Partially Paid'])
        self.assertEqual((home['owed'], home['admission'].bed.bed_id), (900, 'B101'))

        html = self.page('Patient')
        self.assertIn('My prescriptions', html)
        self.assertIn('Cough syrup', html)
        self.assertNotIn('Secret diagnosis', html)
        self.assertNotIn('Someone else', html)
        self.assertNotIn('Sara Ahmed', html)
        self.assertIn('Still to pay</dt><dd>Rs 900.00</dd>', html)
        self.assertEqual(re.findall(r'href="/(?:patients|billing|appointments|pharmacy)/', html), [])   # no links to staff pages

    def test_a_missing_patient_record_gives_a_message_not_a_crash(self):
        self.assertIn('not linked to a patient record', roles.patient_portal(None, TODAY)['error'])


class RoleHomeQueryTests(RoleHomeTestCase):
    def test_each_home_page_uses_a_fixed_number_of_queries(self):
        def count(role):
            self.client.force_login(self.users[role])
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get('/welcome/').status_code, 200)
            return len(queries)

        roles_to_check = ('Doctor', 'Receptionist', 'Pharmacist', 'Patient')
        make_prescription(self.data['p1'], self.data['d1'], date(2031, 5, 1), ['First'])   # so the line prefetch runs from the start
        before = {role: count(role) for role in roles_to_check}
        p1, d1 = self.data['p1'], self.data['d1']
        for n in range(6):
            make_appointment(p1, d1, TODAY + timedelta(days=n % 3), f'1{n}:00', 'Booked')
            rx = make_prescription(p1, d1, date(2031, 6, 1 + n), ['A', 'B'])
            dispense(rx, 1)
            make_payment(make_invoice(p1, TODAY, 'Medicine', 100), 50, TODAY)
            emergency.assign_doctor(emergency.register(None, f'Walk in {n}', 'x', 'High'), d1)
        for role in roles_to_check:
            self.assertEqual(count(role), before[role], role)
