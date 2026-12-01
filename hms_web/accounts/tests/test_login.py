from django.test import Client, TestCase, override_settings

from accounts.models import User

from .helpers import PASSWORD, make_users


class LoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = make_users()

    def login(self, username, password=PASSWORD, **extra):
        return self.client.post('/login/', {'username': username, 'password': password, **extra})

    def test_the_login_page_is_a_real_form_with_a_csrf_token(self):
        response = self.client.get('/login/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertContains(response, 'autocomplete="current-password"')

    def test_every_role_can_sign_in_and_lands_in_the_right_place(self):
        landing = {'Admin': '/', 'Doctor': '/welcome/', 'Receptionist': '/welcome/', 'Pharmacist': '/welcome/', 'Patient': '/welcome/'}
        for role, user in self.users.items():
            client = Client()
            response = client.post('/login/', {'username': user.username, 'password': PASSWORD})
            self.assertRedirects(response, landing[role], fetch_redirect_response=False, msg_prefix=role)
            self.assertEqual(int(client.session['_auth_user_id']), user.pk)

    def test_wrong_password_and_unknown_user_get_the_same_message(self):
        wrong_password = self.login('admin', 'nope')
        unknown_user = self.login('nobody', 'nope')
        for response in (wrong_password, unknown_user):
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Invalid username or password.')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_empty_fields_are_reported(self):
        response = self.client.post('/login/', {'username': '', 'password': ''})
        self.assertContains(response, 'This field is required.')

    def test_a_signed_in_person_who_opens_the_login_page_is_sent_home(self):
        self.client.force_login(self.users['Doctor'])
        self.assertRedirects(self.client.get('/login/'), '/welcome/', fetch_redirect_response=False)

    def test_next_is_followed_when_it_is_a_page_of_this_site(self):
        response = self.login('admin', next='/admin/')
        self.assertRedirects(response, '/admin/', fetch_redirect_response=False)

    def test_next_is_followed_only_to_a_page_the_role_may_open(self):
        cases = [
            ('Doctor', '/', '/welcome/'),                           # the Overview is Admin-only: go home instead of a 403
            ('Doctor', '/reports/?tab=billing', '/welcome/'),
            ('Pharmacist', '/emergency/', '/welcome/'),
            ('Patient', '/patients/P001/', '/welcome/'),
            ('Doctor', '/emergency/?x=1', '/emergency/?x=1'),       # allowed, query string kept
            ('Receptionist', '/billing/', '/billing/'),
            ('Admin', '/pharmacy/', '/pharmacy/'),
            ('Doctor', '/no-such-page/', '/welcome/'),             # unknown page: go home
        ]
        for role, next_url, landing in cases:
            with self.subTest(role=role, next=next_url):
                client = Client()
                response = client.post('/login/', {'username': self.users[role].username, 'password': PASSWORD, 'next': next_url})
                self.assertRedirects(response, landing, fetch_redirect_response=False)

    def test_next_on_the_login_page_of_a_signed_in_person_is_checked_too(self):
        self.client.force_login(self.users['Pharmacist'])
        self.assertRedirects(self.client.get('/login/?next=/billing/'), '/welcome/', fetch_redirect_response=False)
        self.assertRedirects(self.client.get('/login/?next=/pharmacy/'), '/pharmacy/', fetch_redirect_response=False)

    def test_next_pointing_to_another_site_is_ignored(self):
        response = self.login('admin', next='https://evil.example/steal')
        self.assertRedirects(response, '/', fetch_redirect_response=False)

    def test_signing_out_needs_a_post_and_ends_the_session(self):
        self.client.force_login(self.users['Admin'])
        self.assertEqual(self.client.get('/logout/').status_code, 405)       # a link or image cannot sign you out
        self.assertIn('_auth_user_id', self.client.session)
        response = self.client.post('/logout/')
        self.assertRedirects(response, '/login/', fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.get('/').status_code, 302)               # no longer allowed in

    def test_an_inactive_account_is_told_so_only_when_the_password_is_right(self):
        User.objects.filter(username='pharma1').update(is_active=False)
        right = self.login('pharma1')
        wrong = self.login('pharma1', 'nope')
        self.assertContains(right, 'This account is inactive. Contact the administrator.')
        self.assertContains(wrong, 'Invalid username or password.')
        self.assertNotContains(wrong, 'inactive')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_no_code_path_can_sign_in_an_inactive_account(self):
        from django.contrib.auth import authenticate
        User.objects.filter(username='pharma1').update(is_active=False)
        self.assertIsNone(authenticate(username='pharma1', password=PASSWORD))
        self.assertFalse(Client().login(username='pharma1', password=PASSWORD))

    def test_a_correct_password_on_an_inactive_account_does_not_count_as_a_failed_attempt(self):
        User.objects.filter(username='pharma1').update(is_active=False)
        for _ in range(4):
            self.login('pharma1')
        account = User.objects.get(username='pharma1')
        self.assertEqual((account.failed_login_attempts, account.is_locked()), (0, False))

    def test_the_login_form_refuses_a_post_without_the_csrf_token(self):
        strict = Client(enforce_csrf_checks=True)
        response = strict.post('/login/', {'username': 'admin', 'password': PASSWORD})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn('_auth_user_id', strict.session)

    @override_settings(DEBUG=True)
    def test_demo_accounts_are_shown_only_while_debug_is_on(self):
        self.assertContains(self.client.get('/login/'), 'admin123')

    @override_settings(DEBUG=False)
    def test_demo_accounts_are_hidden_when_debug_is_off(self):
        self.assertNotContains(self.client.get('/login/'), 'admin123')

    def test_sessions_end_when_the_browser_closes_and_after_a_working_day(self):
        from django.conf import settings
        self.assertTrue(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)
        self.assertEqual(settings.SESSION_COOKIE_AGE, 8 * 60 * 60)
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)

    def test_a_person_deactivated_while_signed_in_is_signed_out_on_the_next_page(self):
        self.client.force_login(self.users['Admin'])
        self.assertEqual(self.client.get('/').status_code, 200)
        User.objects.filter(username='admin').update(is_active=False)
        self.assertRedirects(self.client.get('/'), '/login/?next=/', fetch_redirect_response=False)
