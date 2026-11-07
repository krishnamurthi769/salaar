"""User manager keyed on email rather than a username."""
from django.contrib.auth.models import BaseUserManager


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)

        # Every account gets an organisation, always. An account with none cannot see its
        # own documents — which looks exactly like data loss, and is a support ticket
        # nobody enjoys diagnosing. Done here so no signup path can forget it.
        from apps.organisations.models import ensure_personal_organization

        try:
            ensure_personal_organization(user)
        except Exception:  # noqa: BLE001
            # A migration or a test may run before the organisations app is ready. Failing
            # signup for that would be worse than an organisation created on first use,
            # which `default_organization_for` already handles.
            import logging

            logging.getLogger("salaar.accounts").warning(
                "could not create a default organisation at signup", exc_info=True)

        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if not extra.get("is_staff") or not extra.get("is_superuser"):
            raise ValueError("A superuser must have is_staff and is_superuser set to True.")
        return self._create_user(email, password, **extra)
