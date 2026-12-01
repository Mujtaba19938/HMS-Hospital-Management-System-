from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import AuthenticationForm

from core.constants import LOGIN_LOCK_MINUTES, MAX_FAILED_LOGINS

from .models import User


class HmsAuthenticationForm(AuthenticationForm):
    """The login form, with the notebook's rules:

    * wrong credentials are rejected with one message that does not say which part was wrong;
    * the third wrong password in a row locks the account, and while it is locked even the correct
      password is refused;
    * an inactive account is refused, but only when the password was right (so nobody can probe for it);
    * a successful login clears the count.
    """

    error_messages = {
        'invalid_login': 'Invalid username or password.',
        'inactive': 'This account is inactive. Contact the administrator.',
    }

    def clean(self):
        username = self.cleaned_data.get('username')
        password = self.cleaned_data.get('password')
        if username is None or not password:
            return self.cleaned_data

        account = User.objects.filter(username=username).first()
        if account is not None and account.is_locked():
            raise forms.ValidationError(self.locked_message(account), code='locked')

        # Django's own backend never authenticates an inactive account, so no code path can sign one in.
        self.user_cache = authenticate(self.request, username=username, password=password)
        if self.user_cache is None:
            if account is not None:
                if not account.is_active and account.check_password(password):
                    # Said only when the password was right, and not counted as a failed attempt.
                    raise forms.ValidationError(self.error_messages['inactive'], code='inactive')
                if account.register_failed_login():
                    raise forms.ValidationError(
                        f'Too many failed attempts ({MAX_FAILED_LOGINS}). This account is locked for {LOGIN_LOCK_MINUTES} minutes.',
                        code='locked')
            raise self.get_invalid_login_error()

        self.confirm_login_allowed(self.user_cache)
        self.user_cache.clear_failed_logins()
        return self.cleaned_data

    @staticmethod
    def locked_message(account):
        minutes = account.minutes_until_unlock()
        return f'This account is locked after too many failed attempts. Try again in {minutes} minute{"s" if minutes != 1 else ""}.'
