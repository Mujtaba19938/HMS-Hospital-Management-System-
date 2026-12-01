from django.test import TestCase


class SetupSmokeTests(TestCase):
    """The project starts and serves its pages."""

    def test_the_login_page_loads(self):
        response = self.client.get('/login/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Sign in')

    def test_the_home_page_sends_a_visitor_to_the_login_page(self):
        response = self.client.get('/')
        self.assertRedirects(response, '/login/?next=/')

    def test_pages_use_the_base_template_and_the_stylesheets(self):
        response = self.client.get('/login/')
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'css/tokens.css')
        self.assertContains(response, 'css/app.css')

    def test_the_django_admin_login_page_exists(self):
        self.assertEqual(self.client.get('/admin/login/').status_code, 200)
