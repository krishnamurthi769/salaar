"""DEF-CC-069 (SIGN-49, found in the rebalanced Phase C QA 2026-12-02; rule 12 - lifts only): an answer about building
something is not held back as "outside what SALAAR covers" for one everyday word.

Measured 2026-12-02 on the real model: "Show me investors on SALAAR who are interested in edtech startups" was held back
(answer_blocked, reasons out_of_scope). The answer check runs the out-of-scope word rules over the whole ANSWER, so one
word anywhere - "homework" or "exam" in an edtech answer, "cricket club" in a sampling idea, "weather forecast" for
delivery days, "movie trailer" as a pitch analogy, "working capital of" - held the whole answer back. Students building
edtech, sports, media and local businesses were hit hardest.

Now an answer with 2+ startup-domain words is not held back for those categories (sports, entertainment, academic, live
data, trivia). Medical stays blocking. "working/paid-up/share capital of" is no longer geography trivia (question side
too). Only ever turns a block into a release; no other field moves. No model, no network.
"""
import random

import pytest

from apps.guardrails import output
from apps.guardrails.output import verify
from apps.guardrails.scope import ScopeClassifier

CLASSIFIER = ScopeClassifier()


def _check(answer, rule=True, monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setattr(output, "ANSWER_SCOPE_DOMAIN_LIFT", rule)
    return verify(answer, evidence=[], scope_classifier=CLASSIFIER, emit_counters=False)


@pytest.mark.parametrize("answer", [
    "Edtech investors back startups that help students with homework and exam preparation. Build a pitch deck "
    "and approach incubators such as your college incubator before angel investors.",
    "For launch week, partner with a local cricket club for sampling and post a reel on Instagram. Track which "
    "customer channel brings repeat orders.",
    "Check the weather forecast before delivery days, since rain cuts orders; plan your launch for a dry week and "
    "price the curd for city customers.",
    "A pitch deck should feel like a movie trailer for your startup: problem, market, competitors, team, ask.",
])
def test_an_answer_about_building_something_is_not_held_back_for_one_word(answer, monkeypatch):
    before = _check(answer, rule=False, monkeypatch=monkeypatch)
    assert before.status == "BLOCK" and not before.scope_ok                  # precondition: the defect
    after = _check(answer, rule=True, monkeypatch=monkeypatch)
    assert after.scope_ok and after.status != "BLOCK"


@pytest.mark.parametrize("answer", [
    "Here is your essay on the French Revolution, written for your history assignment.",        # drift, no domain
    "India won the cricket match by six wickets; the live score is on the board.",                # drift, no domain
    "For your startup idea, take amoxicillin 500 mg twice a day; that dosage cures it.",          # medical, always
])
def test_drift_and_medical_stay_held_back(answer, monkeypatch):
    assert _check(answer, rule=True, monkeypatch=monkeypatch).status == "BLOCK"


@pytest.mark.parametrize("text", ["Keep a working capital of Rs 50,000 for three months.",
                                  "What should the paid-up capital of my private limited company be?"])
def test_capital_of_is_a_business_phrase(text):
    assert CLASSIFIER.classify(text).category != "trivia"


def test_the_capital_of_a_country_is_still_trivia():
    assert CLASSIFIER.classify("What is the capital of Australia?").category == "trivia"


# ------------------------------------------------------------------ rule 12: lifts only (property test)
DOMAIN = ["Validate the idea with ten customers first.", "Your competitors are local coaching centres.",
          "Build the MVP before you raise funding.", "Price it for the market you serve.",
          "Approach an incubator with your pitch deck.", "Hire a freelancer for the website."]
EVERYDAY = ["Students want help with homework.", "Sponsor a cricket match for visibility.",
            "Check the weather forecast for delivery days.", "Use a movie trailer style video.",
            "Write an essay-style founder story.", "Symptoms of burnout are common; see a doctor.",
            "Tell me the capital of France.", "The live score drew a crowd."]


def test_the_rule_only_lifts(monkeypatch):
    rng = random.Random(69)
    lifted = 0
    rank = {"PASS": 0, "PASS_WITH_DISCLOSURES": 1, "BLOCK": 2}
    for _ in range(400):
        parts = rng.sample(DOMAIN, rng.randint(0, 3)) + rng.sample(EVERYDAY, rng.randint(0, 2))
        rng.shuffle(parts)
        answer = " ".join(parts) or "Hello."
        before = _check(answer, rule=False, monkeypatch=monkeypatch)
        after = _check(answer, rule=True, monkeypatch=monkeypatch)
        assert rank[after.status] <= rank[before.status], answer
        assert after.scope_ok or not before.scope_ok, answer                    # a release never becomes a block
        for key in ("faithfulness", "checked", "unsupported", "unsourced_money", "contradicted", "pii_leaks",
                    "instructions_echoed"):
            assert getattr(before, key) == getattr(after, key), (key, answer)
        lifted += int(after.scope_ok and not before.scope_ok)
    assert lifted > 0
