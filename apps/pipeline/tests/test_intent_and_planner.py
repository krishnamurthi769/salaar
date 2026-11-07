

def test_every_specialist_can_actually_be_selected():
    """The Marketing Agent was unreachable — no deliverable mapped to it, so it was
    seeded, displayed, and never used. An agent nothing can call is worse than none."""
    from apps.agents.workers import WORKERS
    from apps.pipeline.planner import _DELIVERABLE_AGENTS

    reachable = set(_DELIVERABLE_AGENTS.values())
    assert reachable == set(WORKERS), (
        f"unreachable specialists: {set(WORKERS) - reachable}"
    )


def test_a_marketing_question_selects_the_marketing_agent():
    from apps.pipeline.intent import analyze
    from apps.pipeline.planner import build_plan

    intent = analyze("How should I acquire customers for my food delivery startup?")
    plan = build_plan(intent, max_tokens=1024)
    assert "marketing" in plan.agents


def test_naming_an_agent_overrides_the_planner():
    """The planner's keyword guess is right by default and wrong when you already know
    who you want. An explicit assignment must win."""
    from apps.pipeline.intent import analyze
    from apps.pipeline.planner import build_plan

    intent = analyze("Analyse the market for a food delivery startup")
    assert build_plan(intent, max_tokens=1024).agents == ["retrieval"]

    chosen = build_plan(intent, max_tokens=1024, only_agents=["marketing", "strategy"])
    assert chosen.agents == ["marketing", "strategy"]


def test_an_unknown_agent_name_is_ignored_not_obeyed():
    """A typo must not produce a plan with no workers in it."""
    from apps.pipeline.intent import analyze
    from apps.pipeline.planner import build_plan

    intent = analyze("Analyse the market")
    plan = build_plan(intent, max_tokens=1024, only_agents=["wizard"])
    assert plan.agents == ["retrieval"], "fall back to the keyword choice"
