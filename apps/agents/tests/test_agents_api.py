"""The agent entity: seeding, tenancy, the emblem, and the API."""
import pytest
from rest_framework.test import APIClient

from apps.agents.identity import DEFAULT_AGENTS, Look
from apps.agents.models_agent import Agent
from apps.agents.services import ensure_default_agents, set_status

pytestmark = pytest.mark.django_db


def api_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def test_the_first_read_seeds_the_six_builtins(user):
    payload = api_for(user).get("/v1/agents").json()
    assert payload["count"] == len(DEFAULT_AGENTS) == 6
    roles = {a["role"] for a in payload["agents"]}
    assert {"Coordinator", "Research Agent", "Finance Agent", "Strategy Agent",
            "Marketing Agent", "Critic"} == roles


def test_seeding_is_idempotent(user):
    api_for(user).get("/v1/agents")
    api_for(user).get("/v1/agents")
    assert Agent.objects.filter(owner=user).count() == 6


def test_every_seeded_agent_has_a_finished_look(user):
    for agent in ensure_default_agents(user):
        look = agent.get_look()
        assert look.motif in ("arch", "butterfly", "peacock")
        assert look.body.startswith("#") and len(look.body) == 7
        assert look.accent.startswith("#")


def test_the_motif_follows_what_the_agent_does(user):
    by_name = {a.name: a.motif for a in ensure_default_agents(user)}
    assert by_name["Research Agent"] == "butterfly"   # gathers and assembles
    assert by_name["Strategy Agent"] == "peacock"     # presents and announces
    assert by_name["Coordinator"] == "arch"           # coordinates and verifies


def test_an_agent_needs_authentication(api_client):
    assert api_client.get("/v1/agents").status_code == 401


def test_agents_are_scoped_to_their_owner(user, fresh_user):
    ensure_default_agents(fresh_user)
    payload = api_for(user).get("/v1/agents").json()
    # The caller's own set is seeded on read; the other account's are never visible.
    assert all(a["name"] in {d.name for d in DEFAULT_AGENTS} for a in payload["agents"])
    assert Agent.objects.filter(owner=fresh_user).count() == 6
    assert Agent.objects.filter(owner=user).count() == 6


def test_another_accounts_agent_is_unreachable(user, fresh_user):
    theirs = ensure_default_agents(fresh_user)[0]
    api = api_for(user)
    assert api.get(f"/v1/agents/{theirs.id}").status_code == 404
    assert api.patch(f"/v1/agents/{theirs.id}", {"name": "hijacked"},
                     format="json").status_code == 404
    assert api.delete(f"/v1/agents/{theirs.id}").status_code == 404
    theirs.refresh_from_db()
    assert theirs.name != "hijacked"


def test_an_agent_can_be_created_with_a_motif(user):
    response = api_for(user).post(
        "/v1/agents",
        {"name": "Grant Scout", "role": "Funding Agent", "purpose": "Finds grants.",
         "motif": "butterfly"},
        format="json")
    assert response.status_code == 201
    assert response.json()["look"]["motif"] == "butterfly"


def test_an_unknown_motif_is_rejected(user):
    response = api_for(user).post("/v1/agents", {"name": "X", "motif": "dragon"},
                                  format="json")
    assert response.status_code == 400
    assert "motif" in response.json()["message"]


def test_a_duplicate_name_is_rejected(user):
    api_for(user).get("/v1/agents")
    response = api_for(user).post("/v1/agents", {"name": "Critic"}, format="json")
    assert response.status_code == 400
    assert "already have an agent" in response.json()["message"]


def test_patching_an_agent_updates_the_look(user):
    agent = ensure_default_agents(user)[0]
    response = api_for(user).patch(f"/v1/agents/{agent.id}",
                                   {"motif": "peacock", "purpose": "Now it presents."},
                                   format="json")
    assert response.status_code == 200
    agent.refresh_from_db()
    assert agent.motif == "peacock"
    assert agent.look["motif"] == "peacock", "the look must not drift from the motif"


def test_an_agent_can_be_deleted(user):
    agent = ensure_default_agents(user)[0]
    assert api_for(user).delete(f"/v1/agents/{agent.id}").status_code == 204
    assert not Agent.objects.filter(id=agent.id).exists()


def test_status_follows_the_worker(user):
    ensure_default_agents(user)
    set_status(user, worker="retrieval", status=Agent.Status.WORKING, activity="Reading sources")
    agent = Agent.objects.get(owner=user, worker="retrieval")
    assert agent.status == "working"
    assert agent.activity == "Reading sources"


def test_status_for_an_unknown_worker_is_ignored(user):
    ensure_default_agents(user)
    set_status(user, worker="does-not-exist", status=Agent.Status.WORKING)
    assert Agent.objects.filter(owner=user, status="working").count() == 0


def test_a_look_survives_a_round_trip():
    look = Look(motif="butterfly", body="#E8A33D", accent="#C04824", material="silk")
    assert Look.from_dict(look.as_dict()) == look


def test_an_invalid_look_falls_back_instead_of_breaking():
    look = Look.from_dict({"motif": "dragon", "body": "not-a-colour", "material": "cheese"})
    assert look.motif == "arch"
    assert look.body.startswith("#")
    assert look.material == "matte"
