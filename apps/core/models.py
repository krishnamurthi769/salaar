"""Shared abstract models. Every table uses a UUID primary key and timestamps."""
import uuid

from django.db import models


class UUIDModel(models.Model):
    """Abstract base: UUID primary key, generated in the application."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimeStampedModel(UUIDModel):
    """Abstract base: UUID key plus created/updated timestamps."""

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class BaseModel(TimeStampedModel):
    """Abstract base used by every domain model in this project."""

    class Meta:
        abstract = True
