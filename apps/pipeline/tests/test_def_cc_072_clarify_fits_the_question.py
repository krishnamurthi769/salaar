"""DEF-CC-072 (SIGN-49, found in the rebalanced Phase C QA 2026-12-02): SALAAR asks a question back only when the answer
really depends on it, and never asks for a budget when money does not decide the answer.

Measured on the real model: every everyday question got a question back first.
- "Write a job post for my first hire..." and "Suggest 5 brand names... and a launch-week plan for Instagram" were met
  with "What budget are you working with?": the words "hire" and "plan" counted as a cost or a plan, and either one
  required a budget.
- "What are the steps to register a private limited company?", "How can we start selling curd and ghee...?" and "How can
  I find small businesses that need a website?" were met with a menu that did not fit them ("Whether this idea is worth
  pursuing / What it will cost to start / How to raise money").

Now the budget is asked for only when money decides the answer (cost, budget, pricing, break-even, a 90-day plan...),
and a question that already says what it wants is answered. Vague asks ("Help me start a business") still get one
question; cost questions and 90-day plans still ask for the budget. No model.
"""
import pytest

from apps.pipeline.intent import analyze


@pytest.mark.parametrize("question", [
    "Write a job post for my first hire: a part-time social media manager for my millet snacks startup in Bengaluru.",
    "I'm starting an organic millet snacks brand in Bengaluru. Suggest 5 brand names, a one-line positioning, and a "
    "launch-week plan for Instagram.",
    "What are the steps to register a private limited company in India, and which documents do I need?",
    "My family runs a small dairy in a village near Guntur. How can we start selling curd and ghee to customers in "
    "Guntur and Vijayawada?",
    "I'm a freelance web designer in Indore. How can I find small businesses or startups that need a website, and how "
    "should I pitch to them?",
    "Help me structure a 10-slide pitch deck for my tutoring app idea.",
])
def test_a_question_that_says_what_it_wants_is_answered(question):
    intent = analyze(question)
    assert not intent.needs_clarification, intent.missing


@pytest.mark.parametrize("question", [
    "Write a job post for my first hire: a part-time social media manager in Bengaluru.",
    "Suggest a launch-week plan for Instagram for my millet snacks brand in Bengaluru.",
])
def test_no_budget_question_when_money_does_not_decide_it(question):
    assert "budget" not in analyze(question).missing


@pytest.mark.parametrize("question,expected", [
    ("Help me start a business", "goal"),                                 # vague: one question is still right
    ("Give me a 90 day plan for my bakery in Pune", "budget"),            # money decides a 90-day plan
    ("What will it cost to open a salon in Pune?", "budget"),             # a cost question
])
def test_questions_that_need_an_answer_first_still_ask(question, expected):
    intent = analyze(question)
    assert intent.needs_clarification and expected in intent.missing, intent.missing
