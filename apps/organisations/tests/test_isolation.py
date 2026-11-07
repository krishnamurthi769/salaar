"""Tenant isolation.

This is the security boundary of the product. A bug here is not a bad screen — it is one
founder reading another founder's rent agreement. So the tests are adversarial: they try to
reach across, and assert they cannot.
"""
from __future__ import annotations

import pytest
from django.apps import apps as django_apps

from apps.conversations.models import Conversation
from apps.knowledge.models import Document
from apps.organisations.models import (
    Membership,
    Organization,
    default_organization_for,
    ensure_personal_organization,
)
from apps.organisations.scoped import for_org

pytestmark = pytest.mark.django_db


@pytest.fixture
def two_businesses(django_user_model):
    """Two founders, two businesses, each with a document and a conversation."""
    a = django_user_model.objects.create_user(
        email="a@example.com", password="Battery-Horse-42!", full_name="Asha")
    b = django_user_model.objects.create_user(
        email="b@example.com", password="Battery-Horse-42!", full_name="Bilal")

    org_a = ensure_personal_organization(a)
    org_b = ensure_personal_organization(b)

    Document.objects.create(owner=a, organization=org_a, title="Asha rent",
                            status=Document.Status.INDEXED)
    Document.objects.create(owner=b, organization=org_b, title="Bilal rent",
                            status=Document.Status.INDEXED)
    Conversation.objects.create(user=a, organization=org_a, title="Asha chat")
    Conversation.objects.create(user=b, organization=org_b, title="Bilal chat")

    return {"a": a, "b": b, "org_a": org_a, "org_b": org_b}


class TestTheBoundaryHolds:
    def test_a_founder_sees_only_their_own_documents(self, two_businesses):
        seen = for_org(Document, two_businesses["org_a"])
        assert [d.title for d in seen] == ["Asha rent"]

    def test_a_founder_sees_only_their_own_conversations(self, two_businesses):
        seen = for_org(Conversation, two_businesses["org_a"])
        assert [c.title for c in seen] == ["Asha chat"]

    def test_no_organisation_returns_nothing_not_everything(self, user):
        """Failing open is the incident. Failing closed is a bug report."""
        Document.objects.create(owner=user, title="orphan", status=Document.Status.INDEXED)
        assert Document.objects.count() == 1, "the row exists"
        assert for_org(Document, None).count() == 0, "and is invisible without an organisation"

    def test_the_two_businesses_do_not_overlap(self, two_businesses):
        a = set(for_org(Document, two_businesses["org_a"]).values_list("id", flat=True))
        b = set(for_org(Document, two_businesses["org_b"]).values_list("id", flat=True))
        assert a and b
        assert not (a & b), "a document is visible to both businesses"


class TestTheOrganisationModel:
    def test_a_user_gets_an_organisation_once(self, two_businesses):
        user = two_businesses["a"]
        first = default_organization_for(user)
        second = ensure_personal_organization(user)
        assert first.id == second.id, "a second organisation was created for the same user"

    def test_a_user_belongs_to_only_their_own(self, two_businesses):
        orgs = set(Organization.for_user(two_businesses["a"]).values_list("id", flat=True))
        assert orgs == {two_businesses["org_a"].id}

    def test_an_anonymous_visitor_belongs_to_none(self):
        from django.contrib.auth.models import AnonymousUser

        assert Organization.for_user(AnonymousUser()).count() == 0

    def test_roles_gate_writing(self, two_businesses):
        org = two_businesses["org_a"]
        user = two_businesses["a"]
        assert org.can_write(user) is True
        assert org.can_administer(user) is True

        Membership.objects.filter(organization=org, user=user).update(role="viewer")
        assert org.can_write(user) is False
        assert org.can_administer(user) is False

    def test_a_stranger_has_no_role(self, two_businesses):
        stranger = type(two_businesses["a"])(email="c@example.com")
        assert two_businesses["org_a"].role_of(stranger) is None
        assert two_businesses["org_a"].can_write(stranger) is False

    def test_slugs_are_unique_even_for_same_named_businesses(self):
        first = Organization.objects.create(name="Sri Lakshmi Tea Point")
        second = Organization.objects.create(name="Sri Lakshmi Tea Point")
        assert first.slug != second.slug


class TestNoModelForgets:
    """A new tenant model that forgets `organization` is a leak waiting for a query."""

    TENANT_MODELS = [
        ("knowledge", "Document"),
        ("knowledge", "KnowledgeSource"),
        ("conversations", "Conversation"),
        ("routines", "Routine"),
        ("missions", "Mission"),
        ("agents", "AgentRun"),
        ("billing", "TokenLedger"),
    ]

    def test_every_tenant_model_carries_an_organisation(self):
        for app_label, model_name in self.TENANT_MODELS:
            model = django_apps.get_model(app_label, model_name)
            fields = {f.name for f in model._meta.get_fields()}
            assert "organization" in fields, (
                f"{app_label}.{model_name} holds business data but has no organization "
                f"field — every query on it crosses tenants"
            )

    def test_every_tenant_model_can_be_scoped(self):
        for app_label, model_name in self.TENANT_MODELS:
            model = django_apps.get_model(app_label, model_name)
            assert for_org(model, None).count() == 0


class TestOrganizationsApi:
    def test_list_organizations_returns_user_orgs(self, api_client, two_businesses):
        user = two_businesses["a"]
        api_client.force_authenticate(user=user)
        response = api_client.get("/v1/organizations")
        assert response.status_code == 200
        body = response.json()
        assert len(body["organizations"]) >= 1
        assert body["current"]["id"] == str(two_businesses["org_a"].id)
        assert body["organizations"][0]["role"] == "owner"

    def test_create_organization_sets_caller_as_owner(self, api_client, two_businesses):
        user = two_businesses["a"]
        api_client.force_authenticate(user=user)
        response = api_client.post(
            "/v1/organizations",
            {"name": "New Venture Labs", "business_type": "AI Tech", "location": "Hyderabad"},
            format="json",
        )
        assert response.status_code == 201
        created_id = response.json()["id"]
        org = Organization.objects.get(id=created_id)
        assert org.name == "New Venture Labs"
        assert org.role_of(user) == Organization.Role.OWNER

    def test_current_organization_endpoint(self, api_client, two_businesses):
        user = two_businesses["b"]
        api_client.force_authenticate(user=user)
        response = api_client.get("/v1/organizations/current")
        assert response.status_code == 200
        assert response.json()["id"] == str(two_businesses["org_b"].id)

    def test_cannot_access_unauthorized_organization(self, api_client, two_businesses):
        user_a = two_businesses["a"]
        api_client.force_authenticate(user=user_a)
        # Attempt to inspect Org B
        response = api_client.get(f"/v1/organizations/{two_businesses['org_b'].id}")
        assert response.status_code == 404

    def test_removed_member_loses_access(self, api_client, two_businesses):
        user_a = two_businesses["a"]
        org_b = two_businesses["org_b"]
        # Add user_a to Org B as member
        Membership.objects.create(organization=org_b, user=user_a, role=Organization.Role.MEMBER)
        api_client.force_authenticate(user=user_a)

        # Now can see Org B
        resp = api_client.get(f"/v1/organizations/{org_b.id}")
        assert resp.status_code == 200

        # Remove membership
        Membership.objects.filter(organization=org_b, user=user_a).delete()

        # Immediate denial
        resp_after = api_client.get(f"/v1/organizations/{org_b.id}")
        assert resp_after.status_code == 404

