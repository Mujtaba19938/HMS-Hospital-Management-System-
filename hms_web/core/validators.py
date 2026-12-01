import re

from django.core.exceptions import ValidationError

from .constants import WEEKDAYS

_PHONE = re.compile(r'^\d{10,15}$')
_SLOT = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')


def validate_phone(value):
    """Digits only, 10 to 15 long (the notebook's contact rule)."""
    if not _PHONE.match(str(value)):
        raise ValidationError('Contact must be digits only, 10 to 15 digits long.')


def validate_optional_phone(value):
    if value:
        validate_phone(value)


def validate_weekdays(value):
    if not isinstance(value, list) or any(day not in WEEKDAYS for day in value):
        raise ValidationError('Working days must be a list using Mon, Tue, Wed, Thu, Fri, Sat, Sun.')


def validate_time_slots(value):
    if not isinstance(value, list) or any(not _SLOT.match(str(slot)) for slot in value):
        raise ValidationError('Time slots must be a list of HH:MM times, for example ["09:00", "09:30"].')
