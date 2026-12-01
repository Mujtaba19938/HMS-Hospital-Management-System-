"""The page shell: navigation, avatar, theme toggle and the things every page must have."""
import re
from datetime import date

from django.contrib.staticfiles import finders
from django.test import TestCase

from accounts.models import User
from accounts.tests.helpers import make_users
from dashboard.navigation import initials, nav_for

BUILT_ENTRIES = {'Home', 'Reports', 'Patients', 'Appointments', 'Admissions', 'Pharmacy', 'Billing', 'Emergency'}          # every page in the navigation now exists


def labels(response_or_items):
    return [item['label'] for item in response_or_items]


class NavigationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = make_users()

    def test_each_role_sees_only_the_entries_it_may_use(self):
        expected = {
            'Admin': ['Home', 'Patients', 'Appointments', 'Admissions', 'Pharmacy', 'Billing', 'Emergency', 'Reports'],
            'Doctor': ['Home', 'Patients', 'Appointments', 'Emergency'],
            'Receptionist': ['Home', 'Patients', 'Appointments', 'Admissions', 'Billing', 'Emergency'],
            'Pharmacist': ['Home', 'Pharmacy'],
            'Patient': ['Home'],
        }
        for role, entries in expected.items():
            self.assertEqual(labels(nav_for(self.users[role])), entries, role)

    def test_home_goes_to_the_overview_for_an_admin_and_the_welcome_page_for_others(self):
        self.assertEqual(nav_for(self.users['Admin'])[0]['url'], '/')
        self.assertEqual(nav_for(self.users['Doctor'])[0]['url'], '/welcome/')

    def test_pages_that_do_not_exist_yet_are_not_links(self):
        for item in nav_for(self.users['Admin']):
            self.assertEqual(item['available'], item['label'] in BUILT_ENTRIES, item['label'])
            if not item['available']:
                self.assertEqual(item['url'], '')

    def test_the_current_page_is_marked(self):
        items = nav_for(self.users['Admin'], current_url_name='overview')
        self.assertEqual([i['label'] for i in items if i['active']], ['Home'])
        self.assertEqual([i['label'] for i in nav_for(self.users['Admin'], current_url_name='login') if i['active']], [])


class InitialsTests(TestCase):
    def test_initials_come_from_the_name_without_a_title(self):
        self.assertEqual(initials(User(username='x', first_name='Dr. Ayesha', last_name='Malik')), 'AM')
        self.assertEqual(initials(User(username='x', first_name='Ali', last_name='Khan')), 'AK')

    def test_the_username_is_used_when_there_is_no_name(self):
        self.assertEqual(initials(User(username='admin')), 'A')
        self.assertEqual(initials(User(username='reception1')), 'R')


class ShellMarkupTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = make_users()

    def page(self, role='Admin', url='/'):
        self.client.force_login(self.users[role])
        return self.client.get(url)

    def test_the_overview_has_the_header_nav_and_a_main_landmark(self):
        response = self.page()
        self.assertContains(response, 'class="site-header"')
        self.assertContains(response, '<nav class="main-nav" aria-label="Main">')
        self.assertContains(response, '<main id="main"')
        self.assertContains(response, 'class="skip-link" href="#main"')
        self.assertContains(response, '<h1 class="page-title">Overview</h1>')

    def test_the_current_page_is_exposed_to_screen_readers_and_every_page_is_linked(self):
        html = self.page().content.decode()
        self.assertEqual(len(re.findall(r'aria-current="page"', html)), 1)
        self.assertRegex(html, r'<a class="nav-link" href="/" aria-current="page">Home</a>')
        self.assertNotIn('is-disabled', html)
        self.assertRegex(html, r'<a class="nav-link" href="/emergency/">Emergency</a>')

    def test_the_avatar_and_menu_show_who_is_signed_in(self):
        html = self.page('Doctor', '/welcome/').content.decode()
        self.assertIn('>AM</summary>', html)
        self.assertIn('Dr. Ayesha Malik', html)
        self.assertIn('class="menu-role">Doctor<', html)

    def test_signing_out_is_a_post_form_with_a_csrf_token(self):
        html = self.page().content.decode()
        form = re.search(r'<form method="post" action="/logout/">(.*?)</form>', html, re.S)
        self.assertIsNotNone(form)
        self.assertIn('csrfmiddlewaretoken', form.group(1))

    def test_the_theme_toggle_is_a_labelled_button(self):
        html = self.page().content.decode()
        self.assertRegex(html, r'<button type="button" class="icon-button" data-theme-toggle aria-label="[^"]+"')

    def test_the_saved_theme_is_applied_before_the_stylesheets_load(self):
        html = self.page().content.decode()
        script, stylesheet = html.index("localStorage.getItem('hms-theme')"), html.index('css/tokens.css')
        self.assertLess(script, stylesheet)

    def test_the_login_page_has_the_theme_toggle_but_no_navigation(self):
        self.client.logout()
        html = self.client.get('/login/').content.decode()
        self.assertIn('data-theme-toggle', html)
        self.assertNotIn('class="site-header"', html)
        self.assertNotIn('main-nav', html)

    def test_the_403_page_keeps_the_shell_for_a_signed_in_person(self):
        response = self.page('Pharmacist', '/')
        self.assertContains(response, 'class="site-header"', status_code=403)

    def test_pages_load_nothing_from_other_websites(self):
        for role, url in (('Admin', '/'), ('Doctor', '/welcome/')):
            html = self.page(role, url).content.decode()
            self.assertEqual(re.findall(r'(?:src|href)="https?://[^"]*"', html), [], url)
        self.client.logout()
        self.assertEqual(re.findall(r'(?:src|href)="https?://[^"]*"', self.client.get('/login/').content.decode()), [])


class StaticFileTests(TestCase):
    def test_the_files_the_pages_refer_to_exist(self):
        for path in ('css/tokens.css', 'css/app.css', 'js/theme.js'):
            self.assertIsNotNone(finders.find(path), path)

    def test_both_themes_define_the_same_tokens(self):
        css = open(finders.find('css/tokens.css'), encoding='utf-8').read()
        blocks = re.findall(r'\{([^{}]*)\}', css)
        token_sets = [set(re.findall(r'(--[\w-]+):', block)) for block in blocks if '--bg' in block]
        self.assertGreaterEqual(len(token_sets), 3)                  # light, dark by setting, dark by system
        dark_names = [names for names in token_sets if '--accent-text' in names]
        for names in token_sets[1:]:
            self.assertTrue(names <= token_sets[0], names - token_sets[0])   # nothing is defined only for dark
        self.assertEqual(token_sets[1], token_sets[2])                # the two dark blocks agree
        self.assertTrue(dark_names)
