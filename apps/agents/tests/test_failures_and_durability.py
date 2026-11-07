import pytest

from apps.agents.models import AgentRun
from apps.agents.orchestrator import AgentOrchestrator
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter


def _router():
    return ModelRouter(providers={"fake": FakeProvider()})


def _explode(spec, state, ctx):
    raise RuntimeError("worker blew up")


@pytest.mark.django_db
def test_a_broken_worker_fails_explicitly_rather_than_dropping_its_step(user):
    events = list(AgentOrchestrator(router=_router(), worker_overrides={"analysis": _explode}).run(
        owner=user, goal="g", workers=["retrieval", "analysis"],
        deliverables=["market_analysis", "cost_model"], evidence=[],
    ))
    run = AgentRun.objects.get(id=events[0][1]["run_id"])
    assert run.status == "failed"
    assert run.error
    step = run.steps.get(node="analysis")
    assert step.status == "failed"
    assert "blew up" in step.error
    # The run still finishes: nothing is left running.
    assert run.unfinished_steps().count() == 0
    assert events[-1][1]["status"] == "failed"
    assert "analysis" in events[-1][1]["failed_workers"]


@pytest.mark.django_db
def test_a_crashed_run_resumes_without_redoing_completed_work(user):
    events = list(AgentOrchestrator(router=_router(), crash_on={"critic"}).run(
        owner=user, goal="g", workers=["retrieval", "analysis"],
        deliverables=["market_analysis", "cost_model"], evidence=[],
    ))
    run = AgentRun.objects.get(id=events[0][1]["run_id"])
    # A crash interrupts rather than fails: the checkpoint is intact and resumable.
    assert run.status == "interrupted"
    assert "crashed" in run.error

    retrieval = run.steps.get(node="retrieval")
    assert retrieval.status == "done"
    attempts_before = retrieval.attempt

    # A fresh orchestrator with no injected crash picks the run back up.
    list(AgentOrchestrator(router=_router()).resume(run))
    run.refresh_from_db()
    retrieval.refresh_from_db()

    assert run.status == "done"
    assert retrieval.attempt == attempts_before, "a completed step must not be redone"
    assert run.unfinished_steps().count() == 0


@pytest.mark.django_db
def test_resuming_a_finished_run_is_a_no_op(user):
    events = list(AgentOrchestrator(router=_router()).run(
        owner=user, goal="g", workers=["retrieval"], deliverables=["market_analysis"], evidence=[],
    ))
    run = AgentRun.objects.get(id=events[0][1]["run_id"])
    assert run.status == "done"
    before = run.steps.get(node="retrieval").attempt
    list(AgentOrchestrator(router=_router()).resume(run))
    run.refresh_from_db()
    assert run.steps.get(node="retrieval").attempt == before


@pytest.mark.django_db
def test_exceeding_the_token_budget_fails_the_run(user):
    events = list(AgentOrchestrator(router=_router(), token_budget=0).run(
        owner=user, goal="g", workers=["retrieval"], deliverables=["market_analysis"], evidence=[],
    ))
    run = AgentRun.objects.get(id=events[0][1]["run_id"])
    assert run.status == "failed"
    assert "budget" in run.error
