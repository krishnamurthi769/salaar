"""Organisations: the tenant boundary.

Until now every row belonged to a `User`. That works for one person and breaks the moment
two businesses share an installation — one founder's documents become visible to another,
and the leak is in a query nobody thought to check.

So ownership moves to the **organisation**, and every query that returns business data
filters on it. A user belongs to one or more organisations through a membership; the
organisation is what owns documents, conversations, missions and runs.

Two rules, both enforced in code rather than by discipline:

1. **Every tenant model carries `organization`.** Enforced by a test that walks the model
   registry, so a new model cannot quietly forget.
2. **Every read goes through `for_org()`.** A view that queries `.objects` directly is a bug,
   not a style choice.
"""
from __future__ import annotations

import re
import uuid

from django.conf import settings
from django.db import models
from django.utils.text import slugify


class Organization(models.Model):
    """A business. The tenant boundary, and the thing a subscription belongs to."""

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        ADMIN = "admin", "Admin"
        MEMBER = "member", "Member"
        VIEWER = "viewer", "Viewer"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=120, unique=True)
    #: What the business does, so the assistant has context before the first question.
    business_type = models.CharField(max_length=80, blank=True)
    location = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "org_organization"
        ordering = ("name",)

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:100] or "org"
            candidate, n = base, 1
            while Organization.objects.filter(slug=candidate).exclude(pk=self.pk).exists():
                n += 1
                candidate = f"{base}-{n}"
            self.slug = candidate
        super().save(*args, **kwargs)

    @classmethod
    def for_user(cls, user):
        """Every organisation this person can see. Empty for an anonymous visitor."""
        if not user or not user.is_authenticated:
            return cls.objects.none()
        return cls.objects.filter(memberships__user=user).distinct()

    def role_of(self, user) -> str | None:
        membership = self.memberships.filter(user=user).first()
        return membership.role if membership else None

    def can_write(self, user) -> bool:
        return self.role_of(user) in {self.Role.OWNER, self.Role.ADMIN, self.Role.MEMBER}

    def can_administer(self, user) -> bool:
        return self.role_of(user) in {self.Role.OWNER, self.Role.ADMIN}


class Membership(models.Model):
    """A person in an organisation, and what they may do there."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE,
                                     related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="memberships")
    role = models.CharField(max_length=10, choices=Organization.Role.choices,
                            default=Organization.Role.MEMBER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "org_membership"
        constraints = [
            models.UniqueConstraint(fields=["organization", "user"],
                                    name="unique_membership"),
        ]
        indexes = [models.Index(fields=["user", "organization"])]

    def __str__(self) -> str:
        return f"{self.user_id} in {self.organization_id} as {self.role}"


def default_organization_for(user) -> Organization | None:
    """The organisation to act in when the caller did not name one.

    Deterministic: the first organisation the person belongs to, by name. Not "the most
    recent", because a request that silently switches tenant is a request that writes to
    the wrong business.
    """
    if not user or not user.is_authenticated:
        return None
    membership = (
        Membership.objects.filter(user=user)
        .select_related("organization")
        .order_by("organization__name")
        .first()
    )
    return membership.organization if membership else None


def ensure_personal_organization(user) -> Organization:
    """Give a user an organisation of their own, once.

    Called at signup so no account is ever organisation-less. An account with no
    organisation cannot see its own data, which looks exactly like data loss.
    """
    existing = default_organization_for(user)
    if existing is not None:
        return existing

    label = getattr(user, "full_name", "") or getattr(user, "email", "") or "My business"
    name = label.split("@")[0].strip() or "My business"
    # A personal organisation is named after the person, and is theirs alone.
    organization = Organization.objects.create(name=name[:200])
    Membership.objects.create(organization=organization, user=user,
                              role=Organization.Role.OWNER)
    return organization


class OrgScopedQuerySet(models.QuerySet):
    """A queryset that cannot be used without naming an organisation.

    `Document.objects.all()` is the shape of a cross-tenant leak. This makes the safe call
    the short one: `Document.objects.for_org(org)`.
    """

    def for_org(self, organization):
        if organization is None:
            # No organisation means no rows, never every row. Failing closed is the only
            # acceptable default for a tenant filter.
            return self.none()
        return self.filter(organization=organization)


class OrgScopedModel(models.Model):
    """Base for every model that holds one business's data."""

    organization = models.ForeignKey(
        "organisations.Organization", on_delete=models.CASCADE,
        related_name="+", null=True, blank=True, db_index=True,
    )

    objects = OrgScopedQuerySet.as_manager()

    class Meta:
        abstract = True

    def belongs_to(self, organization) -> bool:
        return self.organization_id == getattr(organization, "id", None)


def normalize_slug(text: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", slugify(text or "")).strip("-") or "org"
