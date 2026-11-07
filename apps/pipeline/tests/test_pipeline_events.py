import pytest

from apps.guardrails.service import GuardService
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.intent import analyze, parse_budget, parse_horizon
from apps.pipeline.pipeline import ChatPipeline

LONG_REQUEST = (
    "I want to launch an AI-based food delivery startup in Hyderabad with a 5 lakh budget. "
    "Analyse the market, identify competitors, create a business plan, estimate costs, "
    "and prepare a 90 day execution roadmap."
)


def _pipeline():
    provider = FakeProvider()
    return ChatPipeline(guard=GuardService(), router=ModelRouter(providers={"fake": provider})), provider


def test_streamed_text_reassembles_and_usage_is_reported():
    pipeline, _ = _pipeline()
    events = dict()
    tokens, usage, done = [], None, None
    for event, data in pipeline.run(LONG_REQUEST):
        events[event] = events.get(event, 0) + 1
        if event == "token":
            tokens.append(data["text"])
        elif event == "usage":
            usage = data
        elif event == "done":
            done = data
    assert "".join(tokens).strip()
    assert usage["total"] == usage["tokens_in"] + usage["tokens_out"]
    assert done["status"] == "done"
    assert done["citations"] == []


def test_short_request_that_lacks_details_asks_for_them():
    pipeline, provider = _pipeline()
    events = list(pipeline.run("Help me start a business"))
    kinds = [e for e, _ in events]
    assert kinds[0] == "clarify"
    questions = events[0][1]["questions"]
    assert 1 <= len(questions) <= 3
    assert all(q["options"] and q["default"] for q in questions)
    assert provider.calls == 0, "we ask instead of guessing"


def test_plan_event_reports_agents_and_tier():
    pipeline, _ = _pipeline()
    plan = next(data for event, data in pipeline.run(LONG_REQUEST) if event == "plan")
    assert plan["tier"] == "strong"
    assert "retrieval" in plan["agents"]
    assert plan["mode"] == "answer"


class RecordingProvider(FakeProvider):
    """Records exactly what the model was shown."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.seen: list[str] = []

    def stream(self, messages, **kwargs):
        self.seen.extend(m.content for m in messages)
        yield from super().stream(messages, **kwargs)


def test_pii_is_redacted_before_the_model_sees_it():
    provider = RecordingProvider()
    pipeline = ChatPipeline(guard=GuardService(), router=ModelRouter(providers={"fake": provider}))
    list(pipeline.run(
        "Market analysis for my startup in Hyderabad with a 5 lakh budget. "
        "Reach me at founder@example.com or 9876543210"
    ))
    shown = " ".join(provider.seen)
    assert provider.calls == 1
    assert "founder@example.com" not in shown
    assert "9876543210" not in shown
    assert "[REDACTED:EMAIL]" in shown
    assert "[REDACTED:PHONE_IN]" in shown


def test_intent_extraction_parses_indian_money_and_horizon():
    intent = analyze(LONG_REQUEST)
    assert intent.location == "Hyderabad"
    assert intent.budget_inr == 500_000
    assert intent.horizon_days == 90
    assert "market_analysis" in intent.deliverables
    assert "cost_model" in intent.deliverables


@pytest.mark.parametrize("text,expected", [
    ("budget of ₹5 lakh", 500_000),
    ("budget of 5,00,000", 500_000),
    ("budget of 2 crore", 20_000_000),
    ("about 50k", 50_000),
    ("no numbers here", None),
])
def test_parse_budget(text, expected):
    assert parse_budget(text) == expected


@pytest.mark.parametrize("text,expected", [("90 days", 90), ("3 months", 90), ("2 weeks", 14)])
def test_parse_horizon(text, expected):
    assert parse_horizon(text) == expected


def test_every_event_the_pipeline_emits_is_registered():
    """Adding an event without registering it made the whole stream raise
    'Unknown SSE event' — a warning about a degraded step killed the answer."""
    import re
    from pathlib import Path

    from apps.pipeline.streaming import EVENTS

    # Only the pipeline's own yields reach the wire. The orchestrator emits internal
    # events ("result") that the pipeline consumes rather than forwards.
    emitted = set(re.findall(
        r'yield\s*\(\s*"([a-z_]+)"\s*,',
        Path("apps/pipeline/pipeline.py").read_text(),
    ))

    unknown = emitted - set(EVENTS)
    assert not unknown, f"emitted but not registered: {sorted(unknown)}"
