"""Local development settings."""
from .base import *  # noqa: F403

DEBUG = True
ALLOWED_HOSTS = ["*"]
# Email goes to the console in development.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
# Celery runs eagerly so background calls complete inline in development.
CELERY_TASK_ALWAYS_EAGER = True
