"""Celery application. Background work (ingestion, long agent runs) arrives in Phases 3–4."""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

app = Celery("salaar")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
