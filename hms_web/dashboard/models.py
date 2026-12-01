from django.conf import settings
from django.db import models


class DashboardLayout(models.Model):
    """Which Overview cards a person has chosen to show, and in what order (their own copy of the layout).

    `widgets` is an ordered list of card keys such as ["funnel", "billing"]. A person with no row here sees the
    default layout. An empty list is a real choice (every card removed); it is not the same as having no row.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='dashboard_layout')
    widgets = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.user} layout: {", ".join(self.widgets) or "no cards"}'
