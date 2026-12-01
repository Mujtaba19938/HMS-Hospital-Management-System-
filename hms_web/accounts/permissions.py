"""Server-side role checks. Hiding a link is never the protection: every protected view uses one of these.

    @role_required('Admin')              for a function view
    class Page(RoleRequiredMixin, View)  with allowed_roles = ('Admin',)

Someone who is not signed in is sent to the login page; someone signed in with the wrong role gets a 403 page.
"""
from functools import wraps
from urllib.parse import urlsplit

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.urls import Resolver404, resolve


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if request.user.role not in roles:
                raise PermissionDenied
            return view(request, *args, **kwargs)
        wrapper.allowed_roles = tuple(roles)          # read by can_open()
        return wrapper
    return decorator


class RoleRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    allowed_roles = ()

    def test_func(self):
        return self.request.user.role in self.allowed_roles


def can_open(user, url):
    """Whether this signed-in user's role may open the page at `url` (a path on this site).
    Used after login so `?next=` never leads someone to a "not allowed" page. A page with no role rule
    (for example the admin site, which checks staff status itself) counts as open; an unknown path does not."""
    try:
        match = resolve(urlsplit(url).path)
    except Resolver404:
        return False
    view = match.func
    roles = getattr(view, 'allowed_roles', None)
    if roles is None:
        roles = getattr(getattr(view, 'view_class', None), 'allowed_roles', None) or None
    return roles is None or user.role in roles
