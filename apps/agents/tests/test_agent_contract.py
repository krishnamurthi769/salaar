"""The agent configuration contract the blueprint asks for (p4).

An agent with a name and a personality but no permissions, no budget and no version is a
character, not a worker. These tests pin the fields that make it governable.
"""
from __future__ import annotations

import pytest

from apps.agents.models_agent import SNAPSHOT_FIELDS, Agent, AgentVersion, snapshot

pytestmark = pytest.mark.django_db


class TestTheContract:
    def test_a_new_agent_grants_nothing_by_default(self, user):
        """Permissions default to nothing. An agent that can act without being told to
        is an agent nobody authorised."""
        agent = Agent.objects.create(owner=user, name="Researcher")
        assert agent.permissions == {}
        assert agent.approval_policy == {}

    def test_the_blueprint_fields_exist(self, user):
        agent = Agent.objects.create(owner=user, name="Researcher")
        for field in ("model", "reasoning_effort", "max_tokens", "permissions",
                      "approval_policy", "memory_scope", "budget_tokens",
                      "timeout_seconds", "max_iterations", "version"):
            assert hasattr(agent, field), f"{field} is missing from the contract"

    def test_it_has_a_sensible_default_budget_and_timeout(self, user):
        agent = Agent.objects.create(owner=user, name="Researcher")
        assert agent.timeout_seconds > 0
        assert agent.max_iterations > 0


class TestVersioning:
    def test_creating_an_agent_records_version_one(self, auth_client):
        auth_client.post("/v1/agents", {"name": "Market Scout", "role": "Research"},
                         format="json")
        agent = Agent.objects.get(name="Market Scout")
        assert agent.version == 1
        assert agent.versions.count() == 1
        assert agent.versions.first().version == 1

    def test_changing_instructions_makes_a_new_version(self, auth_client):
        created = auth_client.post("/v1/agents", {"name": "Scout"}, format="json").json()
        auth_client.patch(f"/v1/agents/{created['id']}",
                          {"instructions": "Be blunt about risk."}, format="json")
        agent = Agent.objects.get(name="Scout")
        assert agent.version == 2
        assert agent.versions.count() == 2

    def test_the_version_says_what_changed(self, auth_client):
        created = auth_client.post("/v1/agents", {"name": "Scout"}, format="json").json()
        auth_client.patch(f"/v1/agents/{created['id']}",
                          {"instructions": "Be blunt."}, format="json")
        latest = AgentVersion.objects.filter(agent__name="Scout").first()
        assert "instructions" in latest.note

    def test_moving_it_on_the_wall_is_not_a_new_version(self, auth_client):
        """A version number that moves when you drag an icon is one nobody reads."""
        created = auth_client.post("/v1/agents", {"name": "Scout"}, format="json").json()
        auth_client.patch(f"/v1/agents/{created['id']}", {"position": 5}, format="json")
        agent = Agent.objects.get(name="Scout")
        assert agent.version == 1

    def test_a_snapshot_captures_everything_that_defines_behaviour(self, user):
        agent = Agent.objects.create(owner=user, name="Scout",
                                     instructions="Original instructions")
        version = snapshot(agent, note="test")
        for field in SNAPSHOT_FIELDS:
            assert field in version.snapshot, f"{field} was not captured"
        assert version.snapshot["instructions"] == "Original instructions"

    def test_an_old_snapshot_can_be_read_back(self, user):
        """The point of history is being able to see what it used to be."""
        agent = Agent.objects.create(owner=user, name="Scout", instructions="First")
        snapshot(agent, note="v1")
        agent.instructions = "Second"
        agent.version = 2
        agent.save()
        snapshot(agent, note="v2")

        first = agent.versions.get(version=1)
        assert first.snapshot["instructions"] == "First"
