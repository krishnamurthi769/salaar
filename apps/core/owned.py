"""Per-person ownership, enforced in the query (DEF-001, spec v0.3, SIGN-17).

A founder's conversations, attachments, missions, agent runs, approvals and memories are theirs alone, even inside a
shared organisation. Two pieces make that structural rather than a habit:

* `OwnedManager` gives each private model one way to be read by a person: `Model.objects.owned_by(user)`, a filter on
  the owner in the database query. It refuses a missing or anonymous user instead of falling back to every row.
* `OwnerScopedView` is the one way an endpoint reads those models. A view that forgets to say which model it reads
  gets an empty queryset: nothing, never everything.

`apps/core/tests/test_owned_lookups.py` breaks the build if a view module reads a private model any other way.
"""
from __future__ import annotations

from django.db import models


class OwnedQuerySet(models.QuerySet):
    #: The lookup from this model to the person who owns a row, e.g. "user", "owner" or "run__owner".
    owner_lookup = "user"

    def owned_by(self, user):
        if user is None or not getattr(user, "is_authenticated", False):
            raise PermissionError("an owner is required to read private rows")
        return self.filter(**{self.owner_lookup: user})


_QUERYSET_CLASSES: dict[str, type] = {}


def _queryset_class(owner_lookup: str) -> type:
    if owner_lookup not in _QUERYSET_CLASSES:
        _QUERYSET_CLASSES[owner_lookup] = type(f"OwnedQuerySet[{owner_lookup}]", (OwnedQuerySet,),
                                               {"owner_lookup": owner_lookup})
    return _QUERYSET_CLASSES[owner_lookup]


class OwnedManager(models.Manager):
    """The default manager for a private model. Internal code keeps `.objects.filter(...)`; endpoints use
    `.objects.owned_by(user)` (DEF-001-F1 is the follow-up that would close the internal paths too)."""

    def __init__(self, owner_lookup: str = "user") -> None:
        super().__init__()
        self.owner_lookup = owner_lookup

    def get_queryset(self):
        # The lookup lives on a class, not an instance, so it survives every queryset clone (filter, order_by, ...).
        return _queryset_class(self.owner_lookup)(self.model, using=self._db)

    def owned_by(self, user):
        return self.get_queryset().owned_by(user)


class OwnerScopedView:
    """Mix into an APIView or generic view that reads one private model.

    Set `owned_model`. `owned_queryset()` (and `get_queryset()` for generic views) is that model's rows owned by the
    requesting user; `get_owned(pk)` is one of them or None. Without `owned_model` both return nothing.
    """

    owned_model = None

    def owned_queryset(self):
        if self.owned_model is None:
            from django.contrib.auth import get_user_model

            return get_user_model().objects.none()
        return self.owned_model.objects.owned_by(self.request.user)

    def get_queryset(self):
        return self.owned_queryset()

    def get_owned(self, pk):
        return self.owned_queryset().filter(pk=pk).first()
