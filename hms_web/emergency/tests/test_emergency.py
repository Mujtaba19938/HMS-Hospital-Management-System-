"""Emergency: the notebook's section 12 rules as services and web pages, on the hand-counted dataset.

Dataset: E001 Critical Waiting (arrived 2030-01-10 08:00), E002 High Closed (2030-01-10 23:59),
E003 Low In Treatment (2030-02-01 00:00). Doctors: D001 Dr. One and D002 Dr. Two active, D003 Dr. Three inactive.
"""
import re
from datetime import date

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from accounts.models import User
from dashboard.tests.fixtures import at, build_notebook_dataset
from doctors.models import Doctor
from emergency import services
from emergency.models import EmergencyCase
from patients.models import Patient


class EmergencyTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()
        cls.users = {role: User.objects.get(username=name) for role, name in
                     (('Admin', 'admin'), ('Doctor', 'drsmith'), ('Receptionist', 'reception1'), ('Pharmacist', 'pharma1'), ('Patient', 'patient1'))}
        cls.d1, cls.d2, cls.d3 = (Doctor.objects.get(doctor_id=i) for i in ('D001', 'D002', 'D003'))

    def case(self, code):
        return EmergencyCase.objects.get(case_id=code)

    def as_role(self, role):
        self.client.force_login(self.users[role])

    def walk_in(self, priority='Medium', arrival=None, name='Walk In'):
        return services.register(None, name, 'Fell down', priority, arrival or at(date(2030, 1, 10), 9, 0))


class RegisterTests(EmergencyTestCase):
    def test_an_existing_patient_is_registered_under_their_own_name(self):
        case = services.register(Patient.objects.get(patient_id='P001'), 'ignored', '  Chest pain ', 'High', at(date(2030, 1, 7), 14, 30))
        self.assertEqual((case.case_id, case.patient_name, case.reason, case.status), ('E004', 'Ali Khan', 'Chest pain', 'Waiting'))
        self.assertEqual(case.history, ['Registered as High, arrived 2030-01-07 14:30'])

    def test_a_walk_in_needs_only_a_name(self):
        case = self.walk_in(name='  Unknown man ')
        self.assertIsNone(case.patient)
        self.assertEqual(case.patient_name, 'Unknown man')

    def test_the_arrival_defaults_to_now(self):
        case = services.register(None, 'Walk In', 'Burn', 'Low')
        self.assertIsNotNone(case.arrival_time)

    def test_bad_input_is_refused_and_nothing_is_saved(self):
        for args, message in (((None, ' ', 'x', 'Low'), "Enter a patient ID, or the patient's name for a walk-in."),
                              ((None, 'A', ' ', 'Low'), 'Reported reason cannot be blank.'),
                              ((None, 'A', 'x', 'Urgent'), 'Priority must be one of: Critical, High, Medium, Low.')):
            with self.subTest(message), self.assertRaisesMessage(services.EmergencyError, message):
                services.register(*args)
        self.assertEqual(EmergencyCase.objects.count(), 3)


class QueueTests(EmergencyTestCase):
    def test_open_cases_only_most_urgent_first_then_arrival_then_registration(self):
        early_high = self.walk_in('High', at(date(2030, 1, 1), 7, 0))            # E004
        twin = self.walk_in('Critical', at(date(2030, 1, 10), 8, 0))             # E005, same arrival as E001
        earlier_critical = self.walk_in('Critical', at(date(2030, 1, 9), 8, 0))  # E006
        self.assertEqual([c.case_id for c in services.queue()], ['E006', 'E001', 'E005', 'E004', 'E003'])
        self.assertNotIn('E002', [c.case_id for c in services.queue()])           # Closed
        services.transfer(early_high, 'City Hospital')
        self.assertNotIn(early_high.case_id, [c.case_id for c in services.queue()])  # Transferred cases have left
        del twin, earlier_critical


class StatusMoveTests(EmergencyTestCase):
    def test_the_full_path_waiting_assigned_treatment_closed(self):
        case = self.walk_in()
        services.assign_doctor(case, self.d1)
        services.start_treatment(case)
        services.close(case, ' Recovered ')
        case.refresh_from_db()
        self.assertEqual((case.status, case.doctor, case.transfer_to), ('Closed', self.d1, ''))
        self.assertEqual(case.history[1:], ['Assigned to Dr. One', 'Treatment started', 'Closed: Recovered'])

    def test_a_doctor_can_be_changed_while_assigned(self):
        case = self.walk_in()
        services.assign_doctor(case, self.d1)
        services.assign_doctor(case, self.d2)
        case.refresh_from_db()
        self.assertEqual((case.status, case.doctor), ('Assigned', self.d2))

    def test_treatment_cannot_start_before_a_doctor_is_assigned(self):
        with self.assertRaisesMessage(services.EmergencyError, 'Cannot move a case from Waiting to In Treatment.'):
            services.start_treatment(self.case('E001'))

    def test_a_doctor_must_be_active_and_the_case_still_waiting_or_assigned(self):
        with self.assertRaisesMessage(services.EmergencyError, 'Assigned doctor must be active.'):
            services.assign_doctor(self.case('E001'), self.d3)
        with self.assertRaisesMessage(services.EmergencyError, 'A doctor cannot be assigned while the case is In Treatment.'):
            services.assign_doctor(self.case('E003'), self.d1)
        self.assertEqual(self.case('E001').status, 'Waiting')

    def test_transfer_needs_a_destination_and_can_then_only_be_closed(self):
        with self.assertRaisesMessage(services.EmergencyError, 'Transfer destination cannot be blank.'):
            services.transfer(self.case('E001'), '  ')
        services.transfer(self.case('E001'), ' City Hospital ')
        case = self.case('E001')
        self.assertEqual((case.status, case.transfer_to, case.history[-1]), ('Transferred', 'City Hospital', 'Transferred to City Hospital'))
        with self.assertRaisesMessage(services.EmergencyError, 'Cannot move a case from Transferred to In Treatment.'):
            services.start_treatment(case)
        services.close(case)
        self.assertEqual(self.case('E001').history[-1], 'Closed')

    def test_a_closed_case_cannot_move_at_all(self):
        closed = self.case('E002')
        for step, target in ((services.start_treatment, 'In Treatment'), (lambda c: services.transfer(c, 'Ward 3'), 'Transferred'), (services.close, 'Closed')):
            with self.subTest(target), self.assertRaisesMessage(services.EmergencyError, f'Cannot move a case from Closed to {target}.'):
                step(closed)
        with self.assertRaisesMessage(services.EmergencyError, 'A doctor cannot be assigned while the case is Closed.'):
            services.assign_doctor(closed, self.d1)
        with self.assertRaisesMessage(services.EmergencyError, 'Priority cannot be changed while the case is Closed.'):
            services.change_priority(closed, 'Low')

    def test_priority_change_is_recorded(self):
        case, old = services.change_priority(self.case('E003'), 'Critical')
        self.assertEqual((old, case.priority, case.history[-1]), ('Low', 'Critical', 'Priority changed from Low to Critical'))
        with self.assertRaisesMessage(services.EmergencyError, 'Priority must be one of'):
            services.change_priority(case, 'Urgent')


class AccessTests(EmergencyTestCase):
    def test_signed_out_visitors_are_sent_to_login(self):
        response = self.client.get('/emergency/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response['Location'])

    def test_pharmacists_and_patients_get_403(self):
        for role in ('Pharmacist', 'Patient'):
            self.as_role(role)
            for url in ('/emergency/', '/emergency/all/', '/emergency/new/', '/emergency/E001/'):
                with self.subTest(role=role, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)

    def test_a_receptionist_can_see_and_register_but_not_take_clinical_steps(self):
        self.as_role('Receptionist')
        for url in ('/emergency/', '/emergency/all/', '/emergency/new/', '/emergency/E001/'):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        html = self.client.get('/emergency/E001/').content.decode()
        self.assertIn('Only an Admin or a Doctor can', html)
        self.assertNotIn('/emergency/E001/assign/', html)
        self.assertEqual(self.client.post('/emergency/E001/assign/', {'assign-doctor': self.d1.pk}).status_code, 403)
        self.assertEqual(self.case('E001').status, 'Waiting')


class PageTests(EmergencyTestCase):
    def test_the_queue_shows_open_cases_in_order_with_a_simulation_note(self):
        self.as_role('Doctor')
        html = self.client.get('/emergency/').content.decode()
        self.assertIn('practice simulation', html)
        self.assertEqual(re.findall(r'href="/emergency/(E\d+)/"', html), ['E001', 'E003'])
        self.assertIn('2 open cases', html)
        self.assertRegex(html, r'aria-current="page">Emergency</a>')

    def test_the_queue_uses_a_fixed_number_of_queries(self):
        for _ in range(5):
            self.walk_in()
        self.as_role('Admin')
        with CaptureQueriesContext(connection) as queries:
            self.client.get('/emergency/')
        before = len(queries)
        services.assign_doctor(self.walk_in(), self.d1)
        with CaptureQueriesContext(connection) as queries:
            self.client.get('/emergency/')
        self.assertEqual(len(queries), before)

    def test_all_cases_can_be_filtered_by_status_and_searched(self):
        self.as_role('Admin')
        self.assertEqual(re.findall(r'href="/emergency/(E\d+)/"', self.client.get('/emergency/all/').content.decode()), ['E003', 'E002', 'E001'])
        self.assertEqual(re.findall(r'href="/emergency/(E\d+)/"', self.client.get('/emergency/all/?status=Closed').content.decode()), ['E002'])
        self.assertEqual(re.findall(r'href="/emergency/(E\d+)/"', self.client.get('/emergency/all/?q=e003').content.decode()), ['E003'])
        self.assertEqual(self.client.get('/emergency/all/?status=Nope').status_code, 200)

    def test_registering_a_walk_in(self):
        self.as_role('Receptionist')
        response = self.client.post('/emergency/new/', {'patient_name': 'Unknown man', 'reason': 'Fell down', 'priority': 'High',
                                                        'arrival_time': '2030-01-07T14:30'}, follow=True)
        self.assertRedirects(response, '/emergency/E004/')
        self.assertContains(response, 'Case E004 registered for Unknown man (High).')
        self.assertEqual(self.case('E004').history, ['Registered as High, arrived 2030-01-07 14:30'])

    def test_registering_an_existing_patient_by_id(self):
        self.as_role('Doctor')
        self.client.post('/emergency/new/', {'patient_id': 'p002', 'reason': 'Fever', 'priority': 'Low', 'arrival_time': '2030-01-07 14:30'})
        case = self.case('E004')
        self.assertEqual((case.patient.patient_id, case.patient_name), ('P002', 'Sara Ahmed'))

    def test_the_register_form_explains_each_mistake(self):
        self.as_role('Admin')
        for data, message in (({'patient_id': 'P999', 'reason': 'x', 'priority': 'Low'}, 'Patient not found.'),
                              ({'reason': 'x', 'priority': 'Low'}, 'Enter a patient ID, or the patient&#x27;s name for a walk-in.'),
                              ({'patient_name': 'A', 'reason': '   ', 'priority': 'Low'}, 'This field is required.'),
                              ({'patient_name': 'A', 'reason': 'x', 'priority': 'Urgent'}, 'Select a valid choice.'),
                              ({'patient_name': 'A', 'reason': 'x', 'priority': 'Low', 'arrival_time': '07/01/2030'},
                               'Arrival time must be written YYYY-MM-DD HH:MM, for example 2030-01-07 14:30.')):
            with self.subTest(message):
                response = self.client.post('/emergency/new/', data)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, message)
        self.assertEqual(EmergencyCase.objects.count(), 3)

    def test_a_doctor_assigns_starts_and_closes_from_the_detail_page(self):
        self.as_role('Doctor')
        response = self.client.post('/emergency/E001/assign/', {'assign-doctor': self.d2.pk}, follow=True)
        self.assertContains(response, 'Case E001 assigned to Dr. Two.')
        self.assertContains(response, '/emergency/E001/start/')
        self.client.post('/emergency/E001/start/')
        response = self.client.post('/emergency/E001/close/', {'close-outcome': 'Sent home'}, follow=True)
        self.assertContains(response, 'Case E001 closed.')
        self.assertContains(response, 'This case is closed.')
        self.assertNotContains(response, '/emergency/E001/close/')
        self.assertEqual(self.case('E001').history[-1], 'Closed: Sent home')

    def test_inactive_doctors_are_not_offered(self):
        self.as_role('Admin')
        html = self.client.get('/emergency/E001/').content.decode()
        self.assertIn('Dr. One', html)
        self.assertNotIn('Dr. Three', html)
        response = self.client.post('/emergency/E001/assign/', {'assign-doctor': self.d3.pk})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Select a valid choice.')

    def test_a_blank_transfer_is_shown_on_the_form(self):
        self.as_role('Admin')
        response = self.client.post('/emergency/E003/transfer/', {'transfer-destination': '  '})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Transfer destination cannot be blank.')
        self.assertEqual(self.case('E003').status, 'In Treatment')

    def test_a_refused_move_is_shown_as_a_message(self):
        self.as_role('Admin')
        response = self.client.post('/emergency/E001/start/', follow=True)
        self.assertContains(response, 'Cannot move a case from Waiting to In Treatment.')

    def test_priority_change_and_odd_requests(self):
        self.as_role('Admin')
        response = self.client.post('/emergency/E003/priority/', {'priority-priority': 'High'}, follow=True)
        self.assertContains(response, 'Case E003 priority changed from Low to High.')
        self.assertRedirects(self.client.get('/emergency/E003/close/'), '/emergency/E003/')       # GET does nothing
        self.assertRedirects(self.client.post('/emergency/E003/explode/'), '/emergency/E003/')
        self.assertEqual(self.client.get('/emergency/E999/').status_code, 404)
        self.assertEqual(self.case('E003').status, 'In Treatment')
