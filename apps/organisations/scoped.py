"""The one way to read business data.

`Document.objects.all()` is the shape of a cross-tenant leak. This module makes the safe
call the short one, and makes the unsafe call visible in review.
"""
from __future__ import annotations

from apps.organisations.models import default_organization_for


def for_org(model, organization):
    """Rows belonging to one organisation. Never every row.

    A missing organisation returns nothing rather than everything. Failing closed is the
    only acceptable default for a tenant filter: an empty screen is a bug report, a leak is
    an incident.
    """
    if organization is None:
        return model.objects.none()
    return model.objects.filter(organization=organization)


def org_for(request):
    """The organisation a request acts in.

    Explicit wins: a caller may name an organisation they belong to. Otherwise the person's
    default. A caller may never name one they are not a member of.
    """
    from apps.organisations.models import Organization

    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return None

    requested = None
    if hasattr(request, "query_params"):
        requested = request.query_params.get("organization")
    if not requested and hasattr(request, "data"):
        requested = request.data.get("organization")

    if requested:
        candidate = Organization.objects.filter(id=requested, memberships__user=user).first()
        if candidate is not None:
            return candidate
        # Named an organisation they do not belong to: fall through to the default rather
        # than erroring, so a stale client does not lock someone out of their own account.
    return default_organization_for(user)
