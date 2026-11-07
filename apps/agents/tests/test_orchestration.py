"""The Phase 4 exit criterion: assigned work completes, and failures are explicit."""
import pytest

from apps.agents.models import AgentRun
from apps.agents.orchestrator import AgentOrchestrator
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter

WORKER_SETS = [
    (["retrieval"], ["market_analysis"]),
    (["analysis"], ["cost_model"]),
    (["strategy"], ["ninety_day_plan"]),
    (["marketing"], ["market_analysis"]),
    (["retrieval", "analysis"], ["market_analysis", "cost_model"]),
    (["retrieval", "strategy"], ["market_analysis", "ninety_day_plan"]),
    (["analysis", "strategy"], ["cost_model", "ninety_day_plan"]),
    (["retrieval", "analysis", "strategy"], ["market_analysis", "cost_model", "ninety_day_plan"]),
    (["retrieval", "analysis", "strategy", "marketing"], ["market_analysis", "cost_model"]),
    (["retrieval", "marketing"], ["market_analysis"]),
]


def _orchestrator(**options):
    return AgentOrchestrator(router=ModelRouter(providers={"fake": FakeProvider()}), **options)


@pytest.mark.django_db
@pytest.mark.parametrize("workers,deliverables", WORKER_SETS)
def test_every_planned_step_ends_in_a_terminal_state(user, workers, deliverables):
    events = list(_orchestrator().run(
        owner=user, goal="Launch a food delivery startup in Hyderabad",
        workers=workers, deliverables=deliverables, evidence=[],
    ))
    run_id = events[0][1]["run_id"]
    run = AgentRun.objects.get(id=run_id)

    assert run.status == "done"
    steps = {step.node: step for step in run.steps.all()}
    for node in [*workers, "plan", "critic", "finalize"]:
        assert node in steps, f"{node} was never recorded"
        assert steps[node].status in ("done", "failed", "retry")
    assert run.unfinished_steps().count() == 0


@pytest.mark.django_db
def test_task_completion_rate_meets_the_target(user):
    """The exit criterion: >= 0.95 of tasks complete."""
    completed = 0
    for workers, deliverables in WORKER_SETS:
        events = list(_orchestrator().run(
            owner=user, goal="Analyse the market and plan 90 days",
            workers=workers, deliverables=deliverables, evidence=[],
        ))
        if events[-1][1]["status"] == "done":
            completed += 1
    rate = completed / len(WORKER_SETS)
    assert rate >= 0.95, f"completion rate {rate} below target"


@pytest.mark.django_db
def test_the_run_streams_step_events_and_a_result(user):
    events = list(_orchestrator().run(
        owner=user, goal="g", workers=["retrieval"], deliverables=["market_analysis"], evidence=[],
    ))
    kinds = [event for event, _ in events]
    assert kinds[0] == "run"
    assert "step" in kinds
    assert kinds[-1] == "result"
    steps = [data["node"] for event, data in events if event == "step"]
    assert "plan" in steps and "retrieval" in steps and "critic" in steps


@pytest.mark.django_db
def test_evidence_is_passed_to_the_workers(user):
    class Evidence:
        title = "EV market"
        source = "ev.md"
        source_ref = "ev.md"
        source_date = None
        text = "Seven operators serve the city."
        stale = False

    events = list(_orchestrator().run(
        owner=user, goal="analyse the EV market", workers=["retrieval"],
        deliverables=["market_analysis"], evidence=[Evidence()],
    ))
    assert events[-1][1]["status"] == "done"
    run = AgentRun.objects.get(id=events[0][1]["run_id"])
    assert run.state["evidence"][0]["title"] == "EV market"
