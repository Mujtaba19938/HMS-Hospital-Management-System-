"""Appointments: the notebook's booking rules, status changes and role rules, as services and as web pages.

Dates: 2030-01-07 is a Monday, 2030-01-08 a Tuesday, 2030-01-09 a Wednesday.
"""
import re
from datetime import date, time

from django.db import IntegrityError, connection, transaction
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext

from accounts.tests.helpers import make_users
from appointments import services
from appointments.models import Appointment
from dashboard.tests.fixtures import make_appointment, make_doctor, make_patient

MON, TUE, WED = date(2030, 1, 7), date(2030, 1, 8), date(2030, 1, 9)


class AppointmentTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = make_users()                           # also creates patient P001 (Ali Khan) and one doctor
        cls.patient = make_patient('Sara Ahmed', date(2030, 1, 1))
        cls.archived = make_patient('Old Patient', date(2029, 1, 1), status='Archived')
        cls.doctor = make_doctor('Dr. Test', working_days=['Mon', 'Wed'], time_slots=['09:00', '09:30', '10:00'])
        cls.off_duty = make_doctor('Dr. Away', status='Inactive', working_days=['Mon'], time_slots=['09:00'])
        cls.no_slots = make_doctor('Dr. Empty', working_days=['Mon'], time_slots=[])

    def as_role(self, role):
        self.client.force_login(self.users[role])


class BookingRuleTests(AppointmentTestCase):
    def test_a_valid_booking_is_saved_with_history(self):
        a = services.book(self.patient, self.doctor, MON, '09:00')
        self.assertEqual((a.status, a.date, a.slot, a.history), ('Booked', MON, time(9, 0), ['Booked for 2030-01-07 09:00']))
        self.assertTrue(a.appointment_id.startswith('A'))

    def test_every_rule_refuses_with_its_own_message(self):
        cases = [
            ((self.archived, self.doctor, MON, '09:00'), 'Patient record is not active.'),
            ((self.patient, self.off_duty, MON, '09:00'), 'cannot be booked'),
            ((self.patient, self.no_slots, MON, '09:00'), 'cannot be booked'),
            ((self.patient, self.doctor, TUE, '09:00'), 'does not work on Tue'),
            ((self.patient, self.doctor, MON, '09:15'), 'not one of'),
            ((self.patient, self.doctor, MON, '9am'), 'HH:MM'),
            ((self.patient, self.doctor, MON, '25:00'), 'HH:MM'),
        ]
        for args, message in cases:
            with self.assertRaisesMessage(services.AppointmentError, message):
                services.book(*args)
        self.assertEqual(Appointment.objects.count(), 0)

    def test_a_doctor_cannot_be_double_booked(self):
        services.book(self.patient, self.doctor, MON, '09:00')
        with self.assertRaisesMessage(services.AppointmentError, 'already booked'):
            services.book(make_patient('Other', MON), self.doctor, MON, '09:00')

    def test_cancelled_and_no_show_free_the_slot_but_completed_keeps_it(self):
        for status, frees in (('Cancelled', True), ('No-show', True), ('Completed', False), ('Checked-in', False)):
            Appointment.objects.all().delete()
            make_appointment(self.patient, self.doctor, MON, '09:00', status)
            if frees:
                services.book(make_patient('Next', MON), self.doctor, MON, '09:00')
            else:
                with self.assertRaises(services.AppointmentError):
                    services.book(make_patient('Next', MON), self.doctor, MON, '09:00')

    def test_the_database_refuses_a_double_booking_even_if_the_check_is_skipped(self):
        make_appointment(self.patient, self.doctor, MON, '09:00', 'Booked')
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_appointment(self.patient, self.doctor, MON, '09:00', 'Booked')

    def test_free_slots_leave_out_taken_times_and_days_off(self):
        make_appointment(self.patient, self.doctor, MON, '09:30', 'Booked')
        make_appointment(self.patient, self.doctor, MON, '10:00', 'Cancelled')
        self.assertEqual(services.free_slots(self.doctor, MON), ['09:00', '10:00'])
        self.assertEqual(services.free_slots(self.doctor, TUE), [])
        self.assertEqual(services.free_slots(self.off_duty, MON), [])


class RescheduleAndStatusTests(AppointmentTestCase):
    def setUp(self):
        self.a = services.book(self.patient, self.doctor, MON, '09:00')

    def test_reschedule_moves_it_keeps_the_status_and_records_history(self):
        services.reschedule(self.a, WED, '09:30')
        self.a.refresh_from_db()
        self.assertEqual((self.a.date, self.a.slot, self.a.status), (WED, time(9, 30), 'Booked'))
        self.assertEqual(self.a.history[-1], 'Rescheduled from 2030-01-07 09:00 to 2030-01-09 09:30')

    def test_reschedule_rules(self):
        make_appointment(make_patient('Other', MON), self.doctor, WED, '09:30', 'Booked')
        for args, message in (((WED, '09:30'), 'already booked'), ((MON, '09:00'), 'already at that date'), ((TUE, '09:00'), 'does not work')):
            with self.assertRaisesMessage(services.AppointmentError, message):
                services.reschedule(self.a, *args)
        self.a.status = 'Completed'
        with self.assertRaisesMessage(services.AppointmentError, 'Only Booked or Checked-in'):
            services.reschedule(self.a, WED, '10:00')

    def test_status_table_from_the_notebook(self):
        expected = {
            'check-in': {'Booked': 'Checked-in'}, 'complete': {'Booked': 'Completed', 'Checked-in': 'Completed'},
            'no-show': {'Booked': 'No-show'}, 'cancel': {'Booked': 'Cancelled', 'Checked-in': 'Cancelled'},
        }
        for action, moves in expected.items():
            for status in Appointment.Status.values:
                Appointment.objects.filter(pk=self.a.pk).update(status=status)
                self.a.refresh_from_db()
                if status in moves:
                    self.assertEqual(services.change_status(self.a, action).status, moves[status], (action, status))
                else:
                    with self.assertRaisesMessage(services.AppointmentError, 'Cannot'):
                        services.change_status(self.a, action)

    def test_every_change_is_written_to_the_history(self):
        services.change_status(self.a, 'check-in')
        self.a.refresh_from_db()
        self.assertEqual(self.a.history[-1], 'Status changed to Checked-in')


class AccessTests(AppointmentTestCase):
    def setUp(self):
        self.a = services.book(self.patient, self.doctor, MON, '09:00')

    def test_who_may_look(self):
        for role, code in (('Admin', 200), ('Receptionist', 200), ('Doctor', 200), ('Pharmacist', 403), ('Patient', 403)):
            self.as_role(role)
            self.assertEqual(self.client.get('/appointments/?all=1').status_code, code, role)
            self.assertEqual(self.client.get(f'/appointments/{self.a.appointment_id}/').status_code, code, role)

    def test_signed_out_goes_to_login(self):
        for url in ('/appointments/', '/appointments/new/', f'/appointments/{self.a.appointment_id}/', '/appointments/slots/'):
            self.assertIn('/login/', self.client.get(url)['Location'], url)

    def test_only_front_desk_books_reschedules_and_looks_up_free_times(self):
        self.as_role('Doctor')
        self.assertEqual(self.client.get('/appointments/new/').status_code, 403)
        self.assertEqual(self.client.post('/appointments/new/', {}).status_code, 403)
        self.assertEqual(self.client.get(f'/appointments/{self.a.appointment_id}/reschedule/').status_code, 403)
        self.assertEqual(self.client.get('/appointments/slots/').status_code, 403)

    def test_each_role_may_only_press_its_own_buttons(self):
        allowed = {'Receptionist': {'check-in': 302, 'no-show': 302, 'cancel': 302, 'complete': 403},
                   'Doctor': {'check-in': 403, 'no-show': 403, 'cancel': 403, 'complete': 302},
                   'Pharmacist': {'check-in': 403, 'complete': 403}}
        for role, actions in allowed.items():
            for action, code in actions.items():
                Appointment.objects.filter(pk=self.a.pk).update(status='Booked')
                self.as_role(role)
                self.assertEqual(self.client.post(f'/appointments/{self.a.appointment_id}/{action}/').status_code, code, (role, action))
        self.as_role('Admin')
        for action in ('check-in', 'complete'):
            Appointment.objects.filter(pk=self.a.pk).update(status='Booked')
            self.assertEqual(self.client.post(f'/appointments/{self.a.appointment_id}/{action}/').status_code, 302)

    def test_a_doctor_can_complete_but_the_buttons_shown_match(self):
        self.as_role('Doctor')
        html = self.client.get(f'/appointments/{self.a.appointment_id}/').content.decode()
        self.assertIn('>Complete<', html)
        for hidden in ('>Cancel<', '>Check in<', 'Reschedule', 'Mark no-show'):
            self.assertNotIn(hidden, html)
        self.as_role('Receptionist')
        html = self.client.get(f'/appointments/{self.a.appointment_id}/').content.decode()
        for shown in ('>Cancel<', '>Check in<', 'Reschedule', 'Mark no-show'):
            self.assertIn(shown, html)
        self.assertNotIn('>Complete<', html)

    def test_actions_need_post_and_a_csrf_token(self):
        self.as_role('Admin')
        self.assertEqual(self.client.get(f'/appointments/{self.a.appointment_id}/cancel/').status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.users['Admin'])
        self.assertEqual(strict.post(f'/appointments/{self.a.appointment_id}/cancel/').status_code, 403)
        self.assertEqual(Appointment.objects.get(pk=self.a.pk).status, 'Booked')

    def test_unknown_appointments_and_actions_are_404(self):
        self.as_role('Admin')
        self.assertEqual(self.client.get('/appointments/A999/').status_code, 404)
        self.assertEqual(self.client.post('/appointments/A999/cancel/').status_code, 404)
        self.assertEqual(self.client.post(f'/appointments/{self.a.appointment_id}/delete/').status_code, 404)    # nothing is deleted

    def test_a_finished_appointment_cannot_be_changed_by_a_stale_button(self):
        self.as_role('Admin')
        Appointment.objects.filter(pk=self.a.pk).update(status='Completed')
        response = self.client.post(f'/appointments/{self.a.appointment_id}/cancel/', follow=True)
        self.assertContains(response, 'Cannot cancel: the appointment is Completed.')
        self.assertEqual(Appointment.objects.get(pk=self.a.pk).status, 'Completed')


class BookingPageTests(AppointmentTestCase):
    def post(self, **changes):
        data = {'patient_id': 'P002', 'doctor': self.doctor.pk, 'date': '2030-01-07', 'slot': '09:00', **changes}
        return self.client.post('/appointments/new/', data)

    def setUp(self):
        self.as_role('Receptionist')
        self.assertEqual(self.patient.patient_id, 'P002')

    def test_booking_through_the_page(self):
        response = self.client.post('/appointments/new/', {'patient_id': 'P002', 'doctor': self.doctor.pk, 'date': '2030-01-07', 'slot': '09:00'}, follow=True)
        a = Appointment.objects.get()
        self.assertRedirects(response, f'/appointments/{a.appointment_id}/')
        self.assertContains(response, f'Appointment {a.appointment_id} booked for 7 Jan 2030 at 09:00.')

    def test_each_kind_of_mistake_is_explained_and_nothing_is_saved(self):
        for changes, message in ((dict(patient_id='P999'), 'Patient not found.'), (dict(patient_id='P003'), 'not active'),
                                 (dict(date='2030-02-30'), 'real date'), (dict(date='2030-01-08'), 'does not work on Tue'),
                                 (dict(slot='09:15'), 'not one of'), (dict(slot='nine'), 'HH:MM'), (dict(doctor=''), 'required'),
                                 (dict(doctor=self.off_duty.pk), 'valid choice')):
            html = self.post(**changes).content.decode()
            self.assertIn(message, html, changes)
        self.assertEqual(Appointment.objects.count(), 0)

    def test_the_second_booking_of_a_slot_is_refused(self):
        self.post()
        self.assertIn('already booked', self.post(patient_id='P001').content.decode())
        self.assertEqual(Appointment.objects.count(), 1)

    def test_the_form_remembers_what_was_typed(self):
        html = self.post(slot='09:15').content.decode()
        self.assertIn('value="P002"', html)
        self.assertIn('value="09:15"', html)

    def test_only_bookable_doctors_are_offered(self):
        html = self.client.get('/appointments/new/').content.decode()
        self.assertIn('Dr. Test', html)
        self.assertNotIn('Dr. Away', html)
        self.assertNotIn('Dr. Empty', html)

    def test_the_patient_page_links_to_booking_with_the_id_filled_in(self):
        self.assertIn('/appointments/new/?patient=P002', self.client.get('/patients/P002/').content.decode())
        self.assertIn('value="P002"', self.client.get('/appointments/new/?patient=P002').content.decode())
        self.assertNotIn('Book appointment', self.client.get('/patients/P003/').content.decode())       # archived

    def test_the_reschedule_page(self):
        a = services.book(self.patient, self.doctor, MON, '09:00')
        url = f'/appointments/{a.appointment_id}/reschedule/'
        self.assertIn('value="09:00"', self.client.get(url).content.decode())
        self.assertIn('does not work on Tue', self.client.post(url, {'date': '2030-01-08', 'slot': '09:00'}).content.decode())
        response = self.client.post(url, {'date': '2030-01-09', 'slot': '10:00'}, follow=True)
        self.assertContains(response, f'{a.appointment_id} moved to 9 Jan 2030 at 10:00.')
        self.assertEqual(Appointment.objects.get(pk=a.pk).date, WED)

    def test_a_finished_appointment_cannot_be_rescheduled(self):
        a = make_appointment(self.patient, self.doctor, MON, '09:00', 'Completed')
        response = self.client.get(f'/appointments/{a.appointment_id}/reschedule/', follow=True)
        self.assertContains(response, 'Only Booked or Checked-in appointments can be rescheduled')


class FreeSlotsEndpointTests(AppointmentTestCase):
    def setUp(self):
        self.as_role('Receptionist')
        make_appointment(self.patient, self.doctor, MON, '09:30', 'Booked')

    def get(self, **params):
        return self.client.get('/appointments/slots/', {'doctor': self.doctor.pk, 'date': '2030-01-07', **params})

    def test_lists_only_free_times(self):
        self.assertEqual(self.get().json()['slots'], ['09:00', '10:00'])

    def test_says_why_there_is_nothing(self):
        data = self.get(date='2030-01-08').json()
        self.assertEqual((data['slots'], data['reason']), ([], 'Dr. Test does not work on Tue.'))

    def test_the_appointment_being_moved_does_not_block_itself(self):
        a = Appointment.objects.get()
        self.assertIn('09:30', self.get(ignore=a.appointment_id).json()['slots'])

    def test_mistakes_are_a_400(self):
        self.assertEqual(self.get(date='nope').status_code, 400)
        self.assertEqual(self.get(doctor='').status_code, 400)
        self.assertEqual(self.get(doctor='abc').status_code, 400)


class ListPageTests(AppointmentTestCase):
    def setUp(self):
        self.as_role('Admin')
        make_appointment(self.patient, self.doctor, MON, '09:00', 'Booked')
        make_appointment(self.patient, self.doctor, WED, '09:00', 'Completed')
        make_appointment(self.users['Patient'].patient, self.doctor, WED, '09:30', 'Cancelled')

    def ids(self, query):
        html = self.client.get('/appointments/' + query).content.decode()
        return re.findall(r'<th scope="row"><a href="/appointments/(A\d+)/">', html)

    def test_filters(self):
        self.assertEqual(len(self.ids('?all=1')), 3)
        self.assertEqual(len(self.ids('?from=2030-01-07&to=2030-01-07')), 1)
        self.assertEqual(len(self.ids('?all=1&status=Cancelled')), 1)
        self.assertEqual(len(self.ids(f'?all=1&doctor={self.doctor.doctor_id}')), 3)
        self.assertEqual(len(self.ids('?all=1&q=sara')), 2)
        self.assertEqual(len(self.ids('?all=1&q=P001')), 1)

    def test_sorted_by_date_then_time(self):
        self.assertEqual([Appointment.objects.get(appointment_id=i).slot for i in self.ids('?all=1')], [time(9, 0), time(9, 0), time(9, 30)])

    def test_mistakes_fall_back_and_say_so(self):
        for query, message in (('?from=x&to=y', 'real date'), ('?all=1&status=Nope', 'status does not exist'), ('?all=1&doctor=D999', 'doctor does not exist')):
            self.assertIn(message, self.client.get('/appointments/' + query).content.decode(), query)

    def test_the_default_view_is_today_and_the_next_six_days(self):
        html = self.client.get('/appointments/').content.decode()
        from django.utils import timezone
        today = timezone.localdate()
        self.assertIn(f'name="from" value="{today:%Y-%m-%d}"', html)
        self.assertRegex(html, r'class="preset is-active" href="[^"]*" aria-current="true">Next 7 days')

    def test_paging_keeps_the_filters(self):
        for i in range(30):
            make_appointment(self.patient, self.doctor, date(2031, 1, 1), f'{9 + i // 6:02d}:{(i % 6) * 10:02d}', 'Booked')
        html = self.client.get('/appointments/?all=1&status=Booked').content.decode()
        self.assertIn('Page 1 of 2', html)
        self.assertIn('status=Booked&amp;all=1&amp;page=2', html)

    def test_the_list_needs_few_queries_whatever_its_length(self):
        with CaptureQueriesContext(connection) as before:
            self.client.get('/appointments/?all=1')
        for i in range(20):
            make_appointment(self.patient, self.doctor, date(2031, 1, 1), f'{9 + i // 6:02d}:{(i % 6) * 10:02d}', 'Booked')
        with CaptureQueriesContext(connection) as after:
            self.client.get('/appointments/?all=1')
        self.assertEqual(len(before), len(after))

    def test_the_navigation_marks_appointments_as_current(self):
        html = self.client.get('/appointments/').content.decode()
        self.assertRegex(html, r'<a class="nav-link" href="/appointments/" aria-current="page">Appointments</a>')

    def test_search_text_cannot_inject_html(self):
        html = self.client.get('/appointments/?all=1&q=%3Cscript%3Ealert(1)%3C/script%3E').content.decode()
        self.assertNotIn('<script>alert(1)', html)
