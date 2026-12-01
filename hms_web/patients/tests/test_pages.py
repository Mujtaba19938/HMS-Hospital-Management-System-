"""The Patients pages: find, register, view, edit and archive, and who may do each (the notebook's rules)."""
import re
from datetime import date

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from accounts.models import User
from accounts.tests.helpers import PASSWORD, make_users
from dashboard.tests.fixtures import build_notebook_dataset, make_appointment, make_invoice, make_payment
from patients.models import Patient

GOOD = {'name': 'Zara Noor', 'age': '31', 'gender': 'Female', 'blood_group': 'O+', 'contact': '03001234567',
        'address': '12 Lake Road', 'emergency_contact': ''}


class PatientPagesTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()        # P001 Ali Khan, P002 Sara Ahmed, P003 Omar Raza, P004 Hina Baig (Archived)
        cls.users = {role: User.objects.get(username=name) for role, name in
                     (('Admin', 'admin'), ('Doctor', 'drsmith'), ('Receptionist', 'reception1'), ('Pharmacist', 'pharma1'), ('Patient', 'patient1'))}

    def as_role(self, role):
        self.client.force_login(self.users[role])


class ListTests(PatientPagesTestCase):
    def names(self, query=''):
        self.as_role('Admin')
        html = self.client.get('/patients/' + query).content.decode()
        return re.findall(r'<td><a href="/patients/P\d+/">([^<]+)</a></td>', html)

    def test_the_default_list_shows_active_patients_by_id(self):
        self.assertEqual(self.names(), ['Ali Khan', 'Sara Ahmed', 'Omar Raza'])

    def test_status_filter(self):
        self.assertEqual(self.names('?status=archived'), ['Hina Baig'])
        self.assertEqual(len(self.names('?status=all')), 4)
        self.assertEqual(len(self.names('?status=nonsense')), 3)            # a mistake falls back to Active

    def test_search_matches_an_exact_id_part_of_a_name_or_part_of_a_phone_number(self):
        self.assertEqual(self.names('?q=p002'), ['Sara Ahmed'])
        self.assertEqual(self.names('?q=khan'), ['Ali Khan'])
        Patient.objects.filter(patient_id='P003').update(contact='03219876543')
        phone = '03219876543'
        self.assertEqual(self.names(f'?q={phone[-6:]}'), ['Omar Raza'])
        self.assertEqual(self.names('?q=P00'), [])                           # a partial ID is not an ID

    def test_search_respects_the_status_filter_and_can_find_nothing(self):
        self.assertEqual(self.names('?q=hina'), [])
        self.assertEqual(self.names('?q=hina&status=all'), ['Hina Baig'])
        self.as_role('Admin')
        self.assertIn('No patients found matching', self.client.get('/patients/?q=zzz').content.decode())

    def test_search_text_cannot_inject_html(self):
        self.as_role('Admin')
        html = self.client.get('/patients/?q=%3Cscript%3Ealert(1)%3C/script%3E').content.decode()
        self.assertNotIn('<script>alert(1)', html)

    def test_long_lists_are_paged_and_keep_the_search(self):
        for i in range(25):
            Patient.objects.create(name=f'Bulk {i:02d}', age=30, gender='Male', blood_group='A+', contact='03001111111')
        self.as_role('Admin')
        first = self.client.get('/patients/?q=bulk').content.decode()
        self.assertEqual(len(re.findall(r'<td><a href', first)), 20)
        self.assertIn('Page 1 of 2', first)
        self.assertIn('?q=bulk&amp;status=active&amp;page=2', first)
        self.assertEqual(len(re.findall(r'<td><a href', self.client.get('/patients/?q=bulk&page=2').content.decode())), 5)
        self.assertEqual(self.client.get('/patients/?q=bulk&page=999').status_code, 200)       # past the end: the last page

    def test_register_button_only_for_those_who_may_register(self):
        for role, shown in (('Admin', True), ('Receptionist', True), ('Doctor', False)):
            self.as_role(role)
            self.assertEqual('Register patient' in self.client.get('/patients/').content.decode(), shown, role)

    def test_the_navigation_marks_patients_as_current(self):
        self.as_role('Doctor')
        html = self.client.get('/patients/').content.decode()
        self.assertRegex(html, r'<a class="nav-link" href="/patients/" aria-current="page">Patients</a>')

    def test_the_list_needs_few_queries(self):
        self.as_role('Admin')
        with CaptureQueriesContext(connection) as context:
            self.client.get('/patients/')
        self.assertLessEqual(len(context), 10)


class AccessTests(PatientPagesTestCase):
    def test_who_may_look_patients_up(self):
        for role, code in (('Admin', 200), ('Receptionist', 200), ('Doctor', 200), ('Pharmacist', 403), ('Patient', 403)):
            self.as_role(role)
            self.assertEqual(self.client.get('/patients/').status_code, code, role)
            self.assertEqual(self.client.get('/patients/P001/').status_code, code, role)

    def test_signed_out_visitors_are_sent_to_the_login_page(self):
        for url in ('/patients/', '/patients/P001/', '/patients/new/', '/patients/P001/edit/'):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertIn('/login/', response['Location'])

    def test_only_admin_and_receptionist_register_and_edit(self):
        self.as_role('Doctor')
        self.assertEqual(self.client.get('/patients/new/').status_code, 403)
        self.assertEqual(self.client.post('/patients/new/', GOOD).status_code, 403)
        self.assertEqual(self.client.get('/patients/P001/edit/').status_code, 403)
        self.assertEqual(self.client.post('/patients/P001/edit/', GOOD).status_code, 403)
        self.assertFalse(Patient.objects.filter(name='Zara Noor').exists())
        self.assertEqual(Patient.objects.get(patient_id='P001').name, 'Ali Khan')

    def test_only_admin_archives_and_only_by_post(self):
        for role in ('Receptionist', 'Doctor'):
            self.as_role(role)
            self.assertEqual(self.client.post('/patients/P002/archive/').status_code, 403, role)
        self.as_role('Admin')
        self.assertEqual(self.client.get('/patients/P002/archive/').status_code, 405)
        self.assertEqual(Patient.objects.get(patient_id='P002').status, 'Active')

    def test_posting_without_a_csrf_token_is_refused(self):
        from django.test import Client
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.users['Admin'])
        self.assertEqual(strict.post('/patients/new/', GOOD).status_code, 403)
        self.assertEqual(strict.post('/patients/P002/archive/').status_code, 403)

    def test_unknown_patients_are_a_404(self):
        self.as_role('Admin')
        for url in ('/patients/P999/', '/patients/P999/edit/'):
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post('/patients/P999/archive/').status_code, 404)
        self.assertEqual(self.client.post('/patients/P001/delete/').status_code, 404)        # there is no delete


class RegisterTests(PatientPagesTestCase):
    def test_a_valid_registration_gets_the_next_id_and_todays_date(self):
        self.as_role('Receptionist')
        response = self.client.post('/patients/new/', GOOD, follow=True)
        patient = Patient.objects.get(name='Zara Noor')
        self.assertEqual((patient.patient_id, patient.status, patient.registration_date), ('P005', 'Active', date.today()))
        self.assertRedirects(response, '/patients/P005/')
        self.assertContains(response, 'Zara Noor was registered with ID P005.')

    def test_the_id_status_and_date_cannot_be_chosen_by_the_person_registering(self):
        self.as_role('Admin')
        self.client.post('/patients/new/', {**GOOD, 'patient_id': 'P900', 'status': 'Archived', 'registration_date': '2001-01-01'})
        patient = Patient.objects.get(name='Zara Noor')
        self.assertEqual((patient.patient_id, patient.status, patient.registration_date), ('P005', 'Active', date.today()))

    def test_every_bad_value_is_refused_with_a_reason_and_nothing_is_saved(self):
        self.as_role('Admin')
        bad = {'name': ('   ', 'required'), 'age': ('0', 'greater than or equal to 1'), 'age ': ('abc', 'whole number'), 'gender': ('Robot', 'valid choice'),
               'blood_group': ('Z+', 'valid choice'), 'contact': ('12345', 'Contact must be digits only'),
               'emergency_contact': ('abc', 'Contact must be digits only')}
        for key, (value, reason) in bad.items():
            field = key.strip()
            html = self.client.post('/patients/new/', {**GOOD, field: value}).content.decode()
            self.assertIn(reason, html, key)
            self.assertIn('Please fix the 1 highlighted field.', html)
        self.assertFalse(Patient.objects.filter(name='Zara Noor').exists())
        self.assertEqual(Patient.objects.count(), 4)

    def test_age_has_an_upper_limit(self):
        self.as_role('Admin')
        self.assertIn('realistic', self.client.post('/patients/new/', {**GOOD, 'age': '200'}).content.decode())

    def test_the_typed_values_survive_a_mistake(self):
        self.as_role('Admin')
        html = self.client.post('/patients/new/', {**GOOD, 'contact': '12'}).content.decode()
        self.assertIn('value="Zara Noor"', html)
        self.assertIn('aria-invalid', html)

    def test_extra_spaces_in_a_name_are_tidied_and_the_emergency_contact_is_optional(self):
        self.as_role('Admin')
        self.client.post('/patients/new/', {**GOOD, 'name': '  Zara    Noor  '})
        self.assertEqual(Patient.objects.get(patient_id='P005').name, 'Zara Noor')

    def test_the_form_labels_every_field_and_marks_the_required_ones(self):
        self.as_role('Admin')
        html = self.client.get('/patients/new/').content.decode()
        for field in ('name', 'age', 'gender', 'blood_group', 'contact', 'address', 'emergency_contact'):
            self.assertRegex(html, rf'<label for="id_{field}">')
        self.assertEqual(html.count('class="req"'), 5)


class DetailAndEditTests(PatientPagesTestCase):
    def test_the_detail_page_shows_the_record(self):
        self.as_role('Admin')
        html = self.client.get('/patients/P001/').content.decode()
        for text in ('Ali Khan', 'P001', 'O+' if self.data['p1'].blood_group == 'O+' else self.data['p1'].blood_group, 'Recent appointments', 'Admissions'):
            self.assertIn(text, html)
        self.assertIn('In hospital now', html)                       # Ali has a current admission

    def test_ids_are_found_whatever_the_case(self):
        self.as_role('Admin')
        self.assertEqual(self.client.get('/patients/p001/').status_code, 200)

    def test_what_each_role_may_see_follows_the_notebook(self):
        expect = {'Admin': ('Visit records', 'Bills'), 'Doctor': ('Visit records', None), 'Receptionist': (None, 'Bills')}
        for role, (visits, bills) in expect.items():
            self.as_role(role)
            html = self.client.get('/patients/P001/').content.decode()
            self.assertEqual('Visit records' in html, visits is not None, role)
            self.assertEqual('>Bills<' in html, bills is not None, role)

    def test_bills_show_what_is_paid_and_owed(self):
        self.as_role('Receptionist')
        html = self.client.get('/patients/P001/').content.decode()
        self.assertRegex(html, r'INV001</th><td>10 Jan 2030</td><td>Rs 1000.00</td><td>Rs 600.00</td><td>Rs 400.00</td><td>Partially Paid')

    def test_edit_changes_the_details_but_never_the_id_date_or_status(self):
        self.as_role('Receptionist')
        before = Patient.objects.get(patient_id='P001')
        response = self.client.post('/patients/P001/edit/', {**GOOD, 'name': 'Ali K. Khan', 'patient_id': 'P777', 'status': 'Archived'}, follow=True)
        after = Patient.objects.get(patient_id='P001')
        self.assertEqual((after.name, after.contact), ('Ali K. Khan', '03001234567'))
        self.assertEqual((after.status, after.registration_date), (before.status, before.registration_date))
        self.assertContains(response, 'P001 was updated.')
        self.assertFalse(Patient.objects.filter(patient_id='P777').exists())

    def test_a_bad_edit_changes_nothing(self):
        self.as_role('Admin')
        self.client.post('/patients/P001/edit/', {**GOOD, 'contact': '1'})
        self.assertEqual(Patient.objects.get(patient_id='P001').name, 'Ali Khan')

    def test_the_edit_form_starts_with_the_current_values(self):
        self.as_role('Admin')
        self.assertIn('value="Ali Khan"', self.client.get('/patients/P001/edit/').content.decode())

    def test_buttons_follow_the_role(self):
        self.as_role('Doctor')
        html = self.client.get('/patients/P002/').content.decode()
        self.assertNotIn('>Edit<', html)
        self.assertNotIn('>Archive<', html)
        self.as_role('Receptionist')
        html = self.client.get('/patients/P002/').content.decode()
        self.assertIn('>Edit<', html)
        self.assertNotIn('>Archive<', html)
        self.as_role('Admin')
        self.assertIn('>Archive<', self.client.get('/patients/P002/').content.decode())

    def test_the_detail_page_needs_few_queries(self):
        self.as_role('Admin')
        for i in range(12):
            make_appointment(self.data['p2'], self.data['d1'], date(2030, 3, 1 + i), '10:00', 'Completed')
            invoice = make_invoice(self.data['p2'], date(2030, 3, 1 + i), 'Consultation', 100)
            make_payment(invoice, 50, date(2030, 3, 1 + i))
        with CaptureQueriesContext(connection) as context:
            self.client.get('/patients/P002/')
        self.assertLessEqual(len(context), 20)


class ArchiveTests(PatientPagesTestCase):
    def test_archive_and_restore(self):
        self.as_role('Admin')
        response = self.client.post('/patients/P003/archive/', follow=True)
        self.assertContains(response, 'P003 is now Archived.')
        self.assertEqual(Patient.objects.get(patient_id='P003').status, 'Archived')
        self.assertContains(response, '>Restore<')
        response = self.client.post('/patients/P003/restore/', follow=True)
        self.assertContains(response, 'P003 is now Active.')

    def test_a_patient_with_a_current_admission_cannot_be_archived(self):
        self.as_role('Admin')
        response = self.client.post('/patients/P001/archive/', follow=True)
        self.assertContains(response, 'A patient with an active admission cannot be archived.')
        self.assertEqual(Patient.objects.get(patient_id='P001').status, 'Active')
        self.assertIn('disabled', re.search(r'<button[^>]*>Archive</button>', response.content.decode()).group(0))

    def test_a_patient_already_in_that_state_is_told_so(self):
        self.as_role('Admin')
        self.assertContains(self.client.post('/patients/P004/archive/', follow=True), 'P004 is already Archived.')
        self.assertContains(self.client.post('/patients/P003/restore/', follow=True), 'P003 is already Active.')

    def test_nobody_is_deleted_and_history_stays_linked(self):
        self.as_role('Admin')
        before = Patient.objects.count()
        self.client.post('/patients/P003/archive/')
        self.assertEqual(Patient.objects.count(), before)
        self.assertEqual(self.data['p3'].appointments.count(), 2)
