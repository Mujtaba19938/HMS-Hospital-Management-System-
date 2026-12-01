"""Each Admin's own Overview layout: which cards are shown and in what order.

A person with nothing saved sees the default layout. A saved layout is always checked against the card list,
so a card that no longer exists is dropped and a card that was added later shows up in "Add widget"."""
from .models import DashboardLayout
from .registry import WIDGET_BY_KEY, WIDGETS


def default_keys():
    return [widget.key for widget in WIDGETS if widget.default]


def clean_keys(keys):
    """Validate a list of card keys from a person (or from the database). Returns the list, or raises ValueError."""
    if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
        raise ValueError('The layout must be a list of card names.')
    unknown = [key for key in keys if key not in WIDGET_BY_KEY]
    if unknown:
        raise ValueError(f'Unknown card: {unknown[0]}.')
    if len(set(keys)) != len(keys):
        raise ValueError('A card can only be shown once.')
    return keys


def visible_keys(user):
    """The cards this person sees, in order."""
    saved = DashboardLayout.objects.filter(user=user).values_list('widgets', flat=True).first()
    if saved is None:
        return default_keys()
    seen = []
    for key in saved if isinstance(saved, list) else []:
        if key in WIDGET_BY_KEY and key not in seen:
            seen.append(key)
    return seen


def save_keys(user, keys):
    keys = clean_keys(keys)
    DashboardLayout.objects.update_or_create(user=user, defaults={'widgets': keys})
    return keys


def reset(user):
    DashboardLayout.objects.filter(user=user).delete()
    return default_keys()


def hidden_widgets(keys):
    """The cards that are not shown, in their usual order, for the "Add widget" menu."""
    return [widget for widget in WIDGETS if widget.key not in keys]
