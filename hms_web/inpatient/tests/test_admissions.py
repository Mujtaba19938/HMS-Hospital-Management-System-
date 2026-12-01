"""Admissions, discharge and beds: the notebook's section 09 rules, as services and as web pages.

Dataset (dashboard.tests.fixtures): beds B101 Occupied (AD001, Ali P001), B102 Available, B103 Available,
B104 Maintenance, B105 Occupied (AD003, Sara P002); AD002 (Omar P003) was discharged. Patient P004 is Archived.
Daily rates: General 2000, Semi-Private 3500, Private 5000, ICU 10000 (the fixture beds are all General).
"""
import re
from datetime import date

from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext

from accounts.models import User
from dashboard.tests.fixtures import build_notebook_dataset
from inpatient import services
from inpatient.models import Admission, Bed
from patients.models import Patient

D = date(2030, 3, 1)


class AdmissionTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()
        cls.users = {role: User.objects.get(username=name) for role, name in
                     (('Admin', 'admin'), ('Doctor', 'drsmith'), ('Receptionist', 'reception1'), ('Pharmacist', 'pharma1'), ('Patient', 'patient1'))}
        cls.b102, cls.b103, cls.b104, cls.b101 = (Bed.objects.get(bed_id=i) for i in ('B102', 'B103', 'B104', 'B101'))
        cls.omar = Patient.objects.get(patient_id='P003')                     # discharged, free to be admitted
        cls.archived = Patient.objects.get(patient_id='P004')

    def as_role(self, role):
        self.client.force_login(self.users[role])


class AdmitRuleTests(AdmissionTestCase):
    def test_a_valid_admission_takes_the_bed_and_saves_the_rate(self):
        a = services.admit(self.omar, self.b102, self.data['d1'], 'Fever', D)
        self.assertEqual((a.status, a.daily_rate, a.admission_date, a.admission_id), ('Admitted', 2000, D, 'AD004'))
        self.assertEqual(Bed.objects.get(pk=self.b102.pk).status, 'Occupied')

    def test_every_rule_refuses_with_its_own_message_and_changes_nothing(self):
        cases = [
            ((self.archived, self.b102, self.data['d1'], 'x'), 'Patient record is not active.'),
            ((self.data['p1'], self.b102, self.data['d1'], 'x'), 'already has an active admission'),
            ((self.omar, self.b102, self.data['d3'], 'x'), 'doctor is not active'),
            ((self.omar, self.b102, self.data['d1'], '   '), 'Reason'),
            ((self.omar, self.b101, self.data['d1'], 'x'), 'already occupied'),
            ((self.omar, self.b104, self.data['d1'], 'x'), 'under maintenance'),
        ]
        for args, message in cases:
            with self.assertRaisesMessage(services.InpatientError, message):
                services.admit(*args)
        self.assertEqual(Admission.objects.count(), 3)
        self.assertEqual(Bed.objects.get(pk=self.b102.pk).status, 'Available')

    def test_the_bed_rate_follows_the_bed_type(self):
        icu = Bed.objects.create(bed_id='B900', ward='ICU', room='9', bed_type='ICU')
        self.assertEqual(services.admit(self.omar, icu, self.data['d1'], 'x', D).daily_rate, 10000)


class DischargeRuleTests(AdmissionTestCase):
    def setUp(self):
        self.a = Admission.objects.get(admission_id='AD001')          # admitted 2030-01-10, B101, rate 2000

    def test_billable_days_have_a_minimum_of_one(self):
        self.assertEqual([services.billable_days(date(2030, 1, 10), date(2030, 1, d)) for d in (10, 11, 17)], [1, 1, 7])

    def test_discharge_saves_days_and_charge_and_frees_the_bed(self):
        done = services.discharge(self.a, date(2030, 1, 17))
        self.assertEqual((done.status, done.room_days, done.room_charge, done.discharge_date), ('Discharged', 7, 14000, date(2030, 1, 17)))
        self.assertEqual(Bed.objects.get(bed_id='B101').status, 'Available')

    def test_a_same_day_stay_is_one_day(self):
        self.assertEqual(services.discharge(self.a, date(2030, 1, 10)).room_charge, 2000)

    def test_discharge_before_admission_and_double_discharge_are_refused(self):
        with self.assertRaisesMessage(services.InpatientError, 'before the admission date'):
            services.discharge(self.a, date(2030, 1, 9))
        services.discharge(self.a, date(2030, 1, 11))
        with self.assertRaisesMessage(services.InpatientError, 'not currently admitted'):
            services.discharge(self.a, date(2030, 1, 12))
        self.assertEqual(Admission.objects.get(pk=self.a.pk).room_days, 1)

    def test_the_patient_can_be_admitted_again_after_discharge(self):
        services.discharge(self.a, date(2030, 1, 12))
        self.assertEqual(services.admit(self.data['p1'], self.b102, self.data['d1'], 'Return', D).status, 'Admitted')


class MaintenanceRuleTests(AdmissionTestCase):
    def test_only_an_available_bed_can_go_under_maintenance_and_back(self):
        self.assertEqual(services.set_maintenance(self.b102, True).status, 'Maintenance')
        for bed, flag, message in ((self.b101, True, 'occupied bed'), (self.b104, True, 'already under'), (self.b103, False, 'not under maintenance')):
            with self.assertRaisesMessage(services.InpatientError, message):
                services.set_maintenance(bed, flag)
        self.assertEqual(services.set_maintenance(self.b104, False).status, 'Available')


class AccessTests(AdmissionTestCase):
    URLS = ('/admissions/', '/admissions/?view=beds', '/admissions/AD001/', '/admissions/new/', '/admissions/AD001/discharge/')

    def test_only_admin_and_receptionist_get_in(self):
        for role, code in (('Admin', 200), ('Receptionist', 200), ('Doctor', 403), ('Pharmacist', 403), ('Patient', 403)):
            self.as_role(role)
            for url in self.URLS:
                self.assertEqual(self.client.get(url).status_code, code, (role, url))

    def test_signed_out_goes_to_login(self):
        for url in self.URLS:
            self.assertIn('/login/', self.client.get(url)['Location'], url)

    def test_only_admin_manages_beds(self):
        self.as_role('Receptionist')
        self.assertEqual(self.client.get('/admissions/beds/new/').status_code, 403)
        self.assertEqual(self.client.post('/admissions/beds/B102/maintenance/').status_code, 403)
        self.assertEqual(Bed.objects.get(bed_id='B102').status, 'Available')
        self.assertNotIn('Put under maintenance', self.client.get('/admissions/?view=beds').content.decode())
        self.assertNotIn('Add bed', self.client.get('/admissions/?view=beds').content.decode())

    def test_state_changes_need_post_and_csrf(self):
        self.as_role('Admin')
        self.assertEqual(self.client.get('/admissions/beds/B102/maintenance/').status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.users['Admin'])
        self.assertEqual(strict.post('/admissions/beds/B102/maintenance/').status_code, 403)
        for url in ('/admissions/new/', '/admissions/AD001/discharge/'):
            self.assertEqual(strict.post(url, {}).status_code, 403)
        self.assertEqual(Bed.objects.get(bed_id='B102').status, 'Available')

    def test_unknown_things_are_404(self):
        self.as_role('Admin')
        for url in ('/admissions/AD999/', '/admissions/AD999/discharge/'):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.assertEqual(self.client.post('/admissions/beds/B999/maintenance/').status_code, 404)
        self.assertEqual(self.client.post('/admissions/beds/B102/delete/').status_code, 404)


class AdmitPageTests(AdmissionTestCase):
    def setUp(self):
        self.as_role('Receptionist')

    def post(self, **changes):
        data = {'patient_id': 'P003', 'bed': self.b102.pk, 'doctor': self.data['d1'].pk, 'reason': 'Fever', 'admission_date': '2030-03-01', **changes}
        return self.client.post('/admissions/new/', data)

    def test_admitting_through_the_page(self):
        response = self.client.post('/admissions/new/', {'patient_id': 'p003', 'bed': self.b102.pk, 'doctor': self.data['d1'].pk,
                                                         'reason': ' Fever ', 'admission_date': '2030-03-01'}, follow=True)
        self.assertContains(response, 'Omar Raza admitted to bed B102 (AD004).')
        self.assertEqual(Admission.objects.get(admission_id='AD004').reason, 'Fever')

    def test_each_kind_of_mistake_is_explained_and_nothing_is_saved(self):
        for changes, message in ((dict(patient_id='P999'), 'Patient not found.'), (dict(patient_id='P004'), 'not active'),
                                 (dict(patient_id='P001'), 'already has an active admission'), (dict(bed=self.b101.pk), 'valid choice'),
                                 (dict(bed=self.b104.pk), 'valid choice'), (dict(doctor=self.data['d3'].pk), 'valid choice'),
                                 (dict(reason='  '), 'required'), (dict(admission_date='2030-13-01'), 'real date')):
            self.assertIn(message, self.post(**changes).content.decode(), changes)
        self.assertEqual(Admission.objects.count(), 3)

    def test_only_available_beds_and_active_doctors_are_offered(self):
        html = self.client.get('/admissions/new/').content.decode()
        self.assertIn('B102', html)
        self.assertIn('B103', html)
        for hidden in ('B101', 'B104', 'B105', 'Dr. Three'):
            self.assertNotIn(hidden, html)

    def test_a_bed_can_be_preselected_from_the_bed_view(self):
        html = self.client.get(f'/admissions/new/?bed={self.b103.pk}').content.decode()
        self.assertRegex(html, rf'<option value="{self.b103.pk}" selected>')

    def test_the_date_defaults_to_today(self):
        self.assertIn(f'value="{date.today():%Y-%m-%d}"', self.client.get('/admissions/new/').content.decode())

    def test_when_no_bed_is_free_the_page_says_so(self):
        Bed.objects.filter(status='Available').update(status='Maintenance')
        self.assertIn('No bed is available right now', self.client.get('/admissions/new/').content.decode())


class DischargePageTests(AdmissionTestCase):
    def setUp(self):
        self.as_role('Receptionist')

    def test_the_page_previews_the_charge_for_the_chosen_date(self):
        html = self.client.get('/admissions/AD001/discharge/?date=2030-01-17').content.decode()
        self.assertIn('7 billable days', html)
        self.assertIn('Rs 14,000.00', html)
        self.assertIn('value="2030-01-17"', html)
        self.assertNotIn('billable day', self.client.get('/admissions/AD001/discharge/?date=2030-01-01').content.decode())   # before admission
        self.assertEqual(self.client.get('/admissions/AD001/discharge/?date=junk').status_code, 200)

    def test_discharging_through_the_page(self):
        response = self.client.post('/admissions/AD001/discharge/', {'discharge_date': '2030-01-17'}, follow=True)
        self.assertContains(response, 'Ali Khan discharged. 7 billable day(s) x Rs 2,000.00 = Rs 14,000.00 room charge.')
        a = Admission.objects.get(admission_id='AD001')
        self.assertEqual((a.status, a.room_days, a.room_charge), ('Discharged', 7, 14000))
        self.assertEqual(Bed.objects.get(bed_id='B101').status, 'Available')

    def test_a_date_before_admission_is_refused_and_nothing_changes(self):
        html = self.client.post('/admissions/AD001/discharge/', {'discharge_date': '2030-01-09'}).content.decode()
        self.assertIn('before the admission date', html)
        self.assertEqual(Admission.objects.get(admission_id='AD001').status, 'Admitted')

    def test_a_discharged_patient_cannot_be_discharged_again(self):
        response = self.client.get('/admissions/AD002/discharge/', follow=True)
        self.assertContains(response, 'Patient is not currently admitted.')


class BedPageTests(AdmissionTestCase):
    def test_adding_a_bed(self):
        self.as_role('Admin')
        response = self.client.post('/admissions/beds/new/', {'bed_id': 'B200', 'ward': 'North', 'room': '12', 'bed_type': 'ICU'}, follow=True)
        self.assertContains(response, 'Bed B200 added (ICU, North, room 12).')
        self.assertEqual(Bed.objects.get(bed_id='B200').status, 'Available')

    def test_bed_mistakes(self):
        self.as_role('Admin')
        base = {'bed_id': 'B200', 'ward': 'North', 'room': '12', 'bed_type': 'ICU'}
        for changes, message in ((dict(bed_id='b101'), 'already exists'), (dict(bed_id='  '), 'required'), (dict(ward=' '), 'required'),
                                 (dict(room=''), 'required'), (dict(bed_type='Penthouse'), 'valid choice')):
            self.assertIn(message, self.client.post('/admissions/beds/new/', {**base, **changes}).content.decode(), changes)
        self.assertEqual(Bed.objects.count(), 5)

    def test_maintenance_buttons(self):
        self.as_role('Admin')
        self.assertContains(self.client.post('/admissions/beds/B102/maintenance/', follow=True), 'Bed B102 is now under maintenance.')
        self.assertContains(self.client.post('/admissions/beds/B102/available/', follow=True), 'Bed B102 is available again.')
        self.assertContains(self.client.post('/admissions/beds/B101/maintenance/', follow=True), 'An occupied bed cannot be put under maintenance.')

    def test_the_bed_view_shows_wards_status_rate_and_who_is_in_each_bed(self):
        self.as_role('Admin')
        html = self.client.get('/admissions/?view=beds').content.decode()
        self.assertIn('Ali Khan', html)
        self.assertIn('Rs 2,000.00/day', html)
        self.assertEqual(len(re.findall(r'<li class="bed-card', html)), 5)
        self.assertIn('2 occupied', html)
        self.assertIn('2 available', html)
        self.assertIn('1 under maintenance', html)


class ListPageTests(AdmissionTestCase):
    def setUp(self):
        self.as_role('Admin')

    def ids(self, query):
        return re.findall(r'<th scope="row"><a href="/admissions/(AD\d+)/">', self.client.get('/admissions/' + query).content.decode())

    def test_the_default_view_is_who_is_in_hospital_now_oldest_first(self):
        self.assertEqual(self.ids(''), ['AD001', 'AD003'])

    def test_history_search_and_status_filter(self):
        self.assertEqual(sorted(self.ids('?view=history')), ['AD001', 'AD002', 'AD003'])
        self.assertEqual(self.ids('?view=history&status=Discharged'), ['AD002'])
        self.assertEqual(self.ids('?view=history&q=sara'), ['AD003'])
        self.assertEqual(self.ids('?view=history&q=b101'), ['AD001'])
        self.assertEqual(self.ids('?view=history&q=P003'), ['AD002'])

    def test_a_mistaken_view_falls_back(self):
        self.assertEqual(self.ids('?view=nonsense'), ['AD001', 'AD003'])

    def test_discharge_buttons_are_only_on_the_current_view(self):
        self.assertEqual(self.client.get('/admissions/').content.decode().count('>Discharge<'), 2)
        self.assertNotIn('>Discharge<', self.client.get('/admissions/?view=history').content.decode())

    def test_the_navigation_marks_admissions_as_current(self):
        self.assertRegex(self.client.get('/admissions/').content.decode(), r'<a class="nav-link" href="/admissions/" aria-current="page">Admissions</a>')

    def test_search_text_cannot_inject_html(self):
        html = self.client.get('/admissions/?view=history&q=%3Cscript%3Ealert(1)%3C/script%3E').content.decode()
        self.assertNotIn('<script>alert(1)', html)

    def test_query_counts_do_not_grow_with_the_data(self):
        counts = {}
        for view in ('current', 'history', 'beds'):
            with CaptureQueriesContext(connection) as before:
                self.client.get(f'/admissions/?view={view}')
            counts[view] = len(before)
        for i in range(15):
            bed = Bed.objects.create(bed_id=f'X{i:03d}', ward='Extra', room='1', bed_type='General')
            patient = Patient.objects.create(name=f'Extra {i}', age=30, gender='Male', blood_group='A+', contact='03001111111')
            services.admit(patient, bed, self.data['d1'], 'x', D)
        for view in ('current', 'history', 'beds'):
            with CaptureQueriesContext(connection) as after:
                self.client.get(f'/admissions/?view={view}')
            self.assertEqual(len(after), counts[view], view)
