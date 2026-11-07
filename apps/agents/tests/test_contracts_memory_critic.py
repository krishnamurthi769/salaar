import pytest
from django.utils import timezone

from apps.agents.contracts import WORKER_SCHEMA
from apps.agents.critic import critique
from apps.agents.memory import Fact, recall, remember, should_persist
from apps.agents.models import MemoryEntry
from apps.agents.workers import WORKERS, validate_worker_result
from apps.llm.errors import SchemaValidationError
from apps.llm.structured import validate


def test_a_well_formed_worker_result_validates():
    payload = {
        "agent": "retrieval", "status": "completed", "summary": "demand is rising",
        "findings": ["x"], "evidence": ["[1]"], "risks": [],
    }
    assert validate(payload, WORKER_SCHEMA) == payload


def test_a_worker_result_missing_required_fields_is_rejected():
    with pytest.raises(SchemaValidationError):
        validate({"agent": "retrieval"}, WORKER_SCHEMA)


def test_prose_instead_of_a_result_is_coerced_and_then_caught():
    result = validate_worker_result({"agent": "retrieval", "summary": "  hi  "},
                                    spec=WORKERS["retrieval"])
    assert result["summary"] == "hi"
    assert result["findings"] == [] and result["risks"] == []


def test_critic_passes_a_clean_run():
    state = {
        "workers": ["retrieval"],
        "worker_results": {"retrieval": {"status": "completed", "summary": "ok", "evidence": ["[1]"]}},
        "evidence": [{"title": "t"}],
        "tokens_used": 10, "token_budget": 100,
    }
    assert critique(state)["passed"] is True


def test_critic_flags_an_empty_summary_and_missing_worker():
    state = {
        "workers": ["retrieval", "analysis"],
        "worker_results": {"retrieval": {"status": "completed", "summary": ""}},
        "tokens_used": 0, "token_budget": 100,
    }
    verdict = critique(state)
    assert verdict["passed"] is False
    assert "analysis" in verdict["rework"]
    assert "retrieval" in verdict["rework"]


def test_critic_flags_a_failed_worker_and_a_blown_budget():
    state = {
        "workers": ["retrieval"],
        "worker_results": {"retrieval": {"status": "failed", "summary": "", "evidence": []}},
        "tokens_used": 500, "token_budget": 100,
    }
    verdict = critique(state)
    assert verdict["passed"] is False
    assert any("budget" in reason for reason in verdict["reasons"])


def test_critic_flags_uncited_findings_when_sources_were_available():
    state = {
        "workers": ["retrieval"],
        "worker_results": {"retrieval": {
            "status": "completed", "summary": "ok", "findings": ["demand is rising"], "evidence": []}},
        "evidence": [{"title": "t"}],
        "tokens_used": 0, "token_budget": 100,
    }
    verdict = critique(state)
    assert verdict["unsupported_claims"]


@pytest.mark.django_db
def test_memory_only_stores_validated_allowed_facts(user):
    good = Fact(kind=MemoryEntry.Kind.PROFILE, key="location", value={"city": "Hyderabad"})
    assert should_persist(good, validated=True) is True
    assert should_persist(good, validated=False) is False

    episode = Fact(kind=MemoryEntry.Kind.EPISODE, key="run:1", value={"summary": "x"})
    assert should_persist(episode, validated=True) is False

    assert remember(user, good, validated=False) is None
    assert MemoryEntry.objects.filter(user=user).count() == 0
    assert remember(user, good, validated=True) is not None
    assert recall(user)[0]["key"] == "location"


@pytest.mark.django_db
def test_expired_memory_is_not_recalled(user):
    entry = remember(user, Fact(kind=MemoryEntry.Kind.PREFERENCE, key="horizon",
                                value={"horizon_days": 90}), validated=True)
    entry.expires_at = timezone.now() - timezone.timedelta(days=1)
    entry.save(update_fields=["expires_at"])
    assert recall(user) == []


def test_a_worker_flagging_itself_is_a_caveat_not_a_failure():
    """A worker saying "I am not fully confident" is being honest. Sending it back for
    rework spends tokens to reach the same place, and punishing the flag teaches the
    system to hide uncertainty — the opposite of what a grounded product wants."""
    state = {
        "workers": ["retrieval"],
        "worker_results": {"retrieval": {
            "status": "completed", "summary": "ok", "evidence": ["[1]"],
            "requires_review": True}},
        "evidence": [{"title": "t"}],
        "tokens_used": 10, "token_budget": 100,
    }
    verdict = critique(state)
    assert verdict["passed"] is True, "honesty must not fail the run"
    assert "retrieval" not in verdict["rework"], "no pointless rework"
    assert not any("review" in r for r in verdict["reasons"])
    assert any("review" in c for c in verdict["caveats"])


def test_the_caveat_does_not_weaken_the_checks_that_matter():
    """An empty summary is still a failure — the caveat change must not soften it."""
    state = {
        "workers": ["retrieval"],
        "worker_results": {"retrieval": {
            "status": "completed", "summary": "", "requires_review": True}},
        "tokens_used": 0, "token_budget": 100,
    }
    verdict = critique(state)
    assert verdict["passed"] is False
    assert "retrieval" in verdict["rework"]
