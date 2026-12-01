import math
from datetime import timedelta

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.utils import timezone

from core.constants import LOGIN_LOCK_MINUTES, MAX_FAILED_LOGINS


class HmsUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        # A superuser made with `manage.py createsuperuser` is an Admin of the hospital too.
        extra_fields.setdefault('role', User.Role.ADMIN)
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    """A login. The role decides which parts of the system the person may use.

    A Doctor login is linked to one doctor profile and a Patient login to one patient
    record; other roles have no link. ``is_active`` covers the notebook's Active/Inactive
    status. Three wrong passwords in a row lock the account for a while (the notebook's
    rule); an Admin can unlock it from the admin site.
    """

    class Role(models.TextChoices):
        ADMIN = 'Admin'
        DOCTOR = 'Doctor'
        RECEPTIONIST = 'Receptionist'
        PHARMACIST = 'Pharmacist'
        PATIENT = 'Patient'

    role = models.CharField(max_length=20, choices=Role, default=Role.RECEPTIONIST)
    doctor = models.OneToOneField('doctors.Doctor', null=True, blank=True, on_delete=models.SET_NULL, related_name='login')
    patient = models.OneToOneField('patients.Patient', null=True, blank=True, on_delete=models.SET_NULL, related_name='login')
    failed_login_attempts = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    objects = HmsUserManager()

    class Meta:
        constraints = [
            # A Doctor login must have a doctor profile; nobody else may have one.
            models.CheckConstraint(
                condition=(models.Q(role='Doctor', doctor__isnull=False) | (~models.Q(role='Doctor') & models.Q(doctor__isnull=True))),
                name='doctor_link_matches_role',
            ),
            # The same for Patient logins and patient records.
            models.CheckConstraint(
                condition=(models.Q(role='Patient', patient__isnull=False) | (~models.Q(role='Patient') & models.Q(patient__isnull=True))),
                name='patient_link_matches_role',
            ),
        ]

    @property
    def is_staff_role(self):
        """Staff means every account that is not a Patient (as in the notebook dashboard)."""
        return self.role != self.Role.PATIENT

    def has_role(self, *roles):
        return self.role in roles

    # ------------------------------------------------------------------ lockout

    def is_locked(self, now=None):
        return self.locked_until is not None and self.locked_until > (now or timezone.now())

    def minutes_until_unlock(self, now=None):
        if not self.is_locked(now):
            return 0
        return max(1, math.ceil((self.locked_until - (now or timezone.now())).total_seconds() / 60))

    def register_failed_login(self, now=None):
        """Count a wrong password. The third one in a row locks the account. Returns True if it is now locked."""
        now = now or timezone.now()
        self.failed_login_attempts += 1
        if self.failed_login_attempts >= MAX_FAILED_LOGINS:
            self.locked_until = now + timedelta(minutes=LOGIN_LOCK_MINUTES)
            self.failed_login_attempts = 0          # after the lock ends there are three fresh attempts
        self.save(update_fields=['failed_login_attempts', 'locked_until'])
        return self.is_locked(now)

    def clear_failed_logins(self):
        if self.failed_login_attempts or self.locked_until:
            self.failed_login_attempts = 0
            self.locked_until = None
            self.save(update_fields=['failed_login_attempts', 'locked_until'])
