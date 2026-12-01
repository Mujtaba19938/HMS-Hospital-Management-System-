from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.utils import timezone

from .models import User


@admin.action(description='Unlock selected accounts (clear failed logins)')
def unlock_accounts(modeladmin, request, queryset):
    count = queryset.update(failed_login_attempts=0, locked_until=None)
    modeladmin.message_user(request, f'{count} account(s) unlocked.', messages.SUCCESS)


@admin.register(User)
class HmsUserAdmin(UserAdmin):
    list_display = ('username', 'role', 'is_active', 'is_locked_now', 'doctor', 'patient')
    list_filter = ('role', 'is_active')
    actions = [unlock_accounts]
    fieldsets = UserAdmin.fieldsets + (
        ('Hospital role', {'fields': ('role', 'doctor', 'patient')}),
        ('Login lock', {'fields': ('failed_login_attempts', 'locked_until')}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (('Hospital role', {'fields': ('role', 'doctor', 'patient')}),)

    @admin.display(boolean=True, description='Locked')
    def is_locked_now(self, user):
        return user.is_locked(timezone.now())
