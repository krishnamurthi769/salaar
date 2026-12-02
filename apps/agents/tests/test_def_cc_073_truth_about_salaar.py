"""DEF-CC-073 (SIGN-49, found in the rebalanced Phase C QA 2026-12-02): every prompt says what SALAAR is today.

Measured on the real model: asked "Which startups on SALAAR have internships open right now?", an answer told a student
to "search the SALAAR directory for startups tagged frontend" and said "Starto India and the SALAAR platform feature
startups in fintech, SaaS...". No such directory exists. The writer's prompt promised to "connect with the right people"
and never said the ecosystem features are not built; a student's pitch deck was also titled "Starto India". Now the
writer's prompt and every specialist's prompt carry the same statement of what SALAAR has and does not have yet. No
model: this pins the instruction; the real-model check is in the Phase C journeys (recorded in the register).
"""
from apps.agents.workers import WORKERS
from apps.guardrails.domain import SALAAR_TODAY, SYSTEM_PROMPT


def test_the_writer_is_told_what_salaar_is_today():
    assert SALAAR_TODAY in SYSTEM_PROMPT
    assert "__SALAAR_TODAY__" not in SYSTEM_PROMPT
    assert "connect with the right people" not in SYSTEM_PROMPT       # the promise of a feature that does not exist


def test_every_specialist_is_told_too():
    assert WORKERS
    for worker in WORKERS.values():
        assert SALAAR_TODAY in worker.system_prompt(), worker.role


def test_the_statement_names_the_missing_features_and_the_company():
    for words in ("does NOT yet have a directory", "investors", "internships", "cannot introduce or match people",
                  "Starto India is the company that runs SALAAR"):
        assert words in " ".join(SALAAR_TODAY.split()), words
