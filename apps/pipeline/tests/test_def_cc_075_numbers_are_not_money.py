"""DEF-CC-075 (SIGN-49, found re-running the rebalanced Phase C QA 2026-12-02): a number is not a budget, and a pitch
deck, a brand name and a job post each go to the specialist whose job it is.

Measured on the real model: "Help me structure a 10-slide pitch deck for this idea" was answered "I cannot generate a
pitch deck structure for you, because the Research Agent scope does not cover deck formatting". Any number at all made
a question a cost question ("10-slide", "5 brand names", "15 hours a week", the Tamil "first 30 days"), and a pitch deck
had no specialist, so it fell to the Research Agent, which declined. Now only a stated budget makes a cost question; a
pitch deck goes to the Strategy Agent with a slide-by-slide task; brand names go to Marketing; a job post to Operations.
No model.
"""
import pytest

from apps.agents.assignments import TASK_LINES, tasks_for
from apps.pipeline.intent import analyze, extract_deliverables
from apps.pipeline.planner import build_plan


@pytest.mark.parametrize("question", [
    "Help me structure a 10-slide pitch deck for this idea.",
    "Suggest 5 brand names for my snacks brand",
    "Write a job post for a 15 hours a week role",
    "I have 40 litres of milk a day; how do I sell curd in the city?",
])
def test_a_number_alone_is_not_a_cost_question(question):
    assert "cost_model" not in extract_deliverables(question)


@pytest.mark.parametrize("question", ["Open a tea stall with 2 lakh", "I have Rs 80000 to start a bakery",
                                      "I want to start a tiffin service with 50k"])
def test_a_stated_budget_still_is(question):
    assert "cost_model" in extract_deliverables(question)


@pytest.mark.parametrize("question,deliverable,agent", [
    ("Help me structure a 10-slide pitch deck for this idea.", "pitch_deck", "strategy"),
    ("Suggest 5 brand names for my millet snacks brand in Bengaluru", "go_to_market", "marketing"),
    ("Write a job post for a part-time social media manager", "operations", "operations"),
])
def test_each_ask_goes_to_the_specialist_whose_job_it_is(question, deliverable, agent):
    intent = analyze(question)
    assert deliverable in intent.deliverables
    assert agent in build_plan(intent, max_tokens=1024).agents


def test_the_strategy_agent_is_asked_for_the_slides():
    assert TASK_LINES["pitch_deck"] in tasks_for("strategy", ["pitch_deck"])
    assert "slide by slide" in TASK_LINES["pitch_deck"]


def test_pitching_a_service_is_not_a_deck():
    assert "pitch_deck" not in extract_deliverables("How should I pitch my web design services to local shops?")
