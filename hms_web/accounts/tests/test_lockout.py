"""The notebook's rule: three wrong passwords in a row lock the account, and a locked account refuses
even the correct password (notebook tests A04-A11 and T15)."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from core.constants import LOGIN_LOCK_MINUTES, MAX_FAILED_LOGINS

from .helpers import PASSWORD, make_users


class LockoutFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = make_users()

    def attempt(self, username, password):
        return self.client.post('/login/', {'username': username, 'password': password})

    def account(self, username='drsmith'):
        return User.objects.get(username=username)

    def test_the_third_wrong_password_locks_the_account(self):
        first = self.attempt('drsmith', 'bad1')
        second = self.attempt('drsmith', 'bad2')
        third = self.attempt('drsmith', 'bad3')
        self.assertContains(first, 'Invalid username or password.')
        self.assertContains(second, 'Invalid username or password.')
        self.assertContains(third, f'Too many failed attempts ({MAX_FAILED_LOGINS})')
        self.assertContains(third, f'locked for {LOGIN_LOCK_MINUTES} minutes')
        self.assertTrue(self.account().is_locked())

    def test_a_fourth_attempt_with_the_correct_password_is_refused(self):
        for password in ('bad1', 'bad2', 'bad3'):
            self.attempt('drsmith', password)
        response = self.attempt('drsmith', PASSWORD)
        self.assertContains(response, 'This account is locked after too many failed attempts.')
        self.assertContains(response, f'Try again in {LOGIN_LOCK_MINUTES} minutes.')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_the_lock_is_for_a_while_not_for_ever(self):
        for password in ('bad1', 'bad2', 'bad3'):
            self.attempt('drsmith', password)
        User.objects.filter(username='drsmith').update(locked_until=timezone.now() - timedelta(seconds=1))
        response = self.attempt('drsmith', PASSWORD)
        self.assertRedirects(response, '/welcome/', fetch_redirect_response=False)
        account = self.account()
        self.assertEqual((account.failed_login_attempts, account.locked_until), (0, None))     # success clears everything

    def test_after_a_lock_ends_there_are_three_fresh_attempts(self):
        for password in ('bad1', 'bad2', 'bad3'):
            self.attempt('drsmith', password)
        User.objects.filter(username='drsmith').update(locked_until=timezone.now() - timedelta(seconds=1))
        self.assertContains(self.attempt('drsmith', 'bad4'), 'Invalid username or password.')       # not locked again at once
        self.assertEqual(self.account().failed_login_attempts, 1)

    def test_only_consecutive_failures_count(self):
        self.attempt('drsmith', 'bad1')
        self.attempt('drsmith', 'bad2')
        self.assertEqual(self.account().failed_login_attempts, 2)
        self.assertRedirects(self.attempt('drsmith', PASSWORD), '/welcome/', fetch_redirect_response=False)
        self.client.post('/logout/')
        self.assertEqual(self.account().failed_login_attempts, 0)
        self.attempt('drsmith', 'bad3')
        self.attempt('drsmith', 'bad4')
        self.assertFalse(self.account().is_locked())                  # 2 + 2 with a success in between is not 3 in a row

    def test_locking_one_account_does_not_touch_the_others(self):
        for password in ('bad1', 'bad2', 'bad3'):
            self.attempt('drsmith', password)
        self.assertRedirects(self.attempt('pharma1', PASSWORD), '/welcome/', fetch_redirect_response=False)

    def test_failures_for_a_name_that_does_not_exist_lock_nothing_and_look_the_same(self):
        for _ in range(5):
            response = self.attempt('ghost', 'nope')
        self.assertContains(response, 'Invalid username or password.')
        self.assertEqual(User.objects.filter(locked_until__isnull=False).count(), 0)


class LockoutModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_users()['Doctor']
        cls.now = timezone.now()

    def test_register_failed_login_counts_and_locks_on_the_third(self):
        self.assertFalse(self.user.register_failed_login(self.now))
        self.assertFalse(self.user.register_failed_login(self.now))
        self.assertTrue(self.user.register_failed_login(self.now))
        self.assertEqual(self.user.locked_until, self.now + timedelta(minutes=LOGIN_LOCK_MINUTES))
        self.assertEqual(self.user.failed_login_attempts, 0)

    def test_minutes_until_unlock_rounds_up_and_is_zero_when_not_locked(self):
        self.assertEqual(self.user.minutes_until_unlock(self.now), 0)
        for _ in range(3):
            self.user.register_failed_login(self.now)
        self.assertEqual(self.user.minutes_until_unlock(self.now), LOGIN_LOCK_MINUTES)
        self.assertEqual(self.user.minutes_until_unlock(self.now + timedelta(minutes=14, seconds=30)), 1)
        self.assertEqual(self.user.minutes_until_unlock(self.now + timedelta(minutes=LOGIN_LOCK_MINUTES)), 0)

    def test_the_lock_is_saved_in_the_database(self):
        for _ in range(3):
            self.user.register_failed_login(self.now)
        self.assertTrue(User.objects.get(pk=self.user.pk).is_locked(self.now))


class AdminUnlockTests(TestCase):
    def test_an_admin_can_unlock_accounts_from_the_admin_site(self):
        users = make_users()
        admin_user = User.objects.create_superuser('boss', password=PASSWORD)
        for _ in range(3):
            users['Doctor'].register_failed_login()
        self.assertTrue(User.objects.get(username='drsmith').is_locked())

        self.client.force_login(admin_user)
        response = self.client.post('/admin/accounts/user/', {
            'action': 'unlock_accounts', '_selected_action': [users['Doctor'].pk]}, follow=True)
        self.assertContains(response, '1 account(s) unlocked.')
        unlocked = User.objects.get(username='drsmith')
        self.assertEqual((unlocked.failed_login_attempts, unlocked.locked_until), (0, None))
