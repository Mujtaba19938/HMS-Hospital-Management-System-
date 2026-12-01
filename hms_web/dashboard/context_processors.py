from django.utils import timezone

from accounts.models import User

from . import services
from .navigation import initials, nav_for


def attention_total(alert_data):
    """How many things need attention: low or expiring medicines plus open emergency cases."""
    return (len(alert_data['low_stock']) + len(alert_data['expired']) + len(alert_data['expiring_soon'])
            + alert_data['open_emergency'])


def navigation(request):
    """Makes the top navigation, the avatar letters and (for an Admin) the alerts bell available to every page."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}
    match = getattr(request, 'resolver_match', None)
    data = {
        'nav_items': nav_for(user, match.url_name if match else ''),
        'user_initials': initials(user),
        'user_display_name': user.get_full_name() or user.username,
    }
    if user.role == User.Role.ADMIN:
        alert_data = getattr(request, 'hms_alerts', None)
        if alert_data is None:
            alert_data = request.hms_alerts = services.alerts(timezone.localdate())
        data['alert_total'] = attention_total(alert_data)
    return data
