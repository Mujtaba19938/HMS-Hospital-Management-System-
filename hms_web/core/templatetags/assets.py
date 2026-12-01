"""{% asset 'js/theme.js' %}: the static URL plus ?v=<file's last-change time>.

The development server sends no caching rules, so browsers can keep running an old copy of a script or
stylesheet after it changes. The version number changes whenever the file does, so the browser fetches
the new copy straight away, and keeps using its cached one while nothing has changed."""
import os

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def asset(path):
    url = static(path)
    found = finders.find(path)
    if not found:
        return url

    return f'{url}?v={int(os.path.getmtime(found))}'
