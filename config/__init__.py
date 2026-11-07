"""SALAAR project package. The Celery app is imported so it is always loaded."""
from config.celery import app as celery_app

__all__ = ("celery_app",)
