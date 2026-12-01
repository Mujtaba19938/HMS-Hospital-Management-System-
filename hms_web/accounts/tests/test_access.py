"""Who may open what. The rule is enforced on the server, not by hiding links."""
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.views import View

from accounts.models import User
from accounts.permissions import RoleRequiredMixin, can_open, role_required

from .helpers import PASSWORD, make_users

NON_ADMIN_ROLES = ['Doctor', 'Receptionist', 'Pharmacist', 'Patient']


class OverviewAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = make_users()

    def test_a_visitor_is_sent_to_the_login_page_and_returns_afterwards(self):
        response = self.client.get('/')
        self.assertRedirects(response, '/login/?next=/', fetch_redirect_response=False)

    def test_the_admin_can_open_the_overview(self):
        self.client.force_login(self.users['Admin'])
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Overview')

    def test_every_other_role_gets_a_403_page(self):
        for role in NON_ADMIN_ROLES:
            client = self.client_class()
            client.force_login(self.users[role])
            response = client.get('/')
            self.assertEqual(response.status_code, 403, role)
            self.assertContains(response, 'You are not allowed to open this page', status_code=403)
            self.assertNotContains(response, 'card-funnel', status_code=403)         # no card data reaches another role
            self.assertNotContains(response, 'Rs ', status_code=403)

    def test_the_403_page_names_the_person_and_offers_a_way_back(self):
        self.client.force_login(self.users['Receptionist'])
        response = self.client.get('/')
        self.assertContains(response, 'reception1', status_code=403)
        self.assertContains(response, 'Go to your home page', status_code=403)
        self.assertContains(response, 'href="/welcome/"', status_code=403)

    def test_a_role_change_takes_effect_on_the_very_next_page(self):
        self.client.force_login(self.users['Admin'])
        self.assertEqual(self.client.get('/').status_code, 200)
        User.objects.filter(username='admin').update(role='Receptionist')
        self.assertEqual(self.client.get('/').status_code, 403)

    def test_a_superuser_made_with_createsuperuser_is_an_admin_of_the_hospital(self):
        boss = User.objects.create_superuser('boss', password=PASSWORD)
        self.assertEqual(boss.role, 'Admin')
        self.client.force_login(boss)
        self.assertEqual(self.client.get('/').status_code, 200)


class WelcomePageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = make_users()

    def test_a_visitor_must_sign_in(self):
        self.assertRedirects(self.client.get('/welcome/'), '/login/?next=/welcome/', fetch_redirect_response=False)

    def test_each_non_admin_role_sees_its_own_intro(self):
        expected = {'Doctor': 'visit records', 'Receptionist': 'unpaid bills', 'Pharmacist': 'medicine stock', 'Patient': 'prescriptions and bills'}
        for role, words in expected.items():
            client = self.client_class()
            client.force_login(self.users[role])
            response = client.get('/welcome/')
            self.assertContains(response, 'Welcome,')
            self.assertContains(response, words, msg_prefix=role)

    def test_the_admin_is_sent_straight_to_the_overview(self):
        self.client.force_login(self.users['Admin'])
        self.assertRedirects(self.client.get('/welcome/'), '/', fetch_redirect_response=False)


class RoleDecoratorTests(TestCase):
    """The building blocks that later phases use to protect their pages."""

    @classmethod
    def setUpTestData(cls):
        cls.users = make_users()
        cls.factory = RequestFactory()

    def request_as(self, user):
        request = self.factory.get('/secret/')
        request.user = user
        return request

    def test_role_required_decorator(self):
        @role_required('Admin', 'Doctor')
        def page(request):
            return HttpResponse('ok')

        from django.contrib.auth.models import AnonymousUser
        self.assertEqual(page(self.request_as(self.users['Admin'])).status_code, 200)
        self.assertEqual(page(self.request_as(self.users['Doctor'])).status_code, 200)
        with self.assertRaises(PermissionDenied):
            page(self.request_as(self.users['Pharmacist']))
        redirect = page(self.request_as(AnonymousUser()))
        self.assertEqual(redirect.status_code, 302)
        self.assertTrue(redirect.url.startswith('/login/?next=/secret/'))
        self.assertEqual(page.allowed_roles, ('Admin', 'Doctor'))

    def test_can_open_reads_the_role_rule_of_each_page(self):
        doctor, pharmacist = self.users['Doctor'], self.users['Pharmacist']
        self.assertFalse(can_open(doctor, '/'))                        # Overview, Admin only
        self.assertTrue(can_open(doctor, '/appointments/?status=Booked'))
        self.assertTrue(can_open(doctor, '/welcome/'))                 # any signed-in person
        self.assertTrue(can_open(pharmacist, '/pharmacy/M001/'))
        self.assertFalse(can_open(pharmacist, '/patients/'))
        self.assertTrue(can_open(pharmacist, '/admin/'))               # the admin site checks staff status itself
        self.assertFalse(can_open(pharmacist, '/nowhere/'))

    def test_role_required_mixin(self):
        class Secret(RoleRequiredMixin, View):
            allowed_roles = ('Pharmacist',)

            def get(self, request):
                return HttpResponse('ok')

        view = Secret.as_view()
        self.assertEqual(view(self.request_as(self.users['Pharmacist'])).status_code, 200)
        with self.assertRaises(PermissionDenied):
            view(self.request_as(self.users['Admin']))
