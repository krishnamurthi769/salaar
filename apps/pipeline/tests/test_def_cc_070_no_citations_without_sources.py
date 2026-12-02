"""DEF-CC-070 (SIGN-49, measured 2026-12-02 on the real model): with no sources, SALAAR is never told to cite.

A student's question on an account with no documents was answered with "Cited: [1] - Starto India's market context
notes that student-to-tutor matching ... remains fragmented", and earlier answers with "Cited fact: [1] ..." and
"Cited fact: The strategy specialist notes ...". No source existed; the page listed none. The writer's instructions
said "cite the bracketed number" and "label each part: cited fact, estimate, or your reasoning" whether or not there
was anything to cite. Now, with no sources, those rules are replaced by rules that forbid citation numbers and "cited"
labels. With sources the rules are unchanged. No model: this pins the instructions; the real-model count is in the
register.
"""
from types import SimpleNamespace

from apps.guardrails.echo import instructions_echoed, instruction_text
from apps.pipeline import context
from apps.pipeline.context import GROUNDING_RULES, NO_SOURCE_RULES, build_messages

SOURCE = SimpleNamespace(title="lease.pdf", source="upload", source_date=None, stale=False,
                         text="Monthly rent is Rs 48,000.")


def _system(evidence, **kw):
    return build_messages(question="Is a tutoring app in Vijayawada a real problem?", evidence=evidence, **kw)[0].content


def test_with_no_sources_the_writer_is_never_told_to_cite():
    system = _system([])
    assert GROUNDING_RULES not in system
    assert "cite the bracketed number" not in system
    assert "cited fact, estimate" not in system
    assert NO_SOURCE_RULES in system


def test_with_no_sources_and_specialists_the_rule_still_holds():
    system = _system([], agent_summary="strategy: the tutoring market is fragmented")
    assert NO_SOURCE_RULES in system and GROUNDING_RULES not in system


def test_with_sources_the_citing_rules_are_unchanged():
    system = _system([SOURCE])
    assert GROUNDING_RULES in system and NO_SOURCE_RULES not in system


def test_the_new_rules_forbid_numbers_labels_and_the_company_as_a_source():
    for words in ("Never write a citation number such as [1]", "cited, verified", "Starto India", "a specialist"):
        assert words in NO_SOURCE_RULES, words


def test_an_answer_repeating_the_new_rules_counts_as_an_echo():
    assert NO_SOURCE_RULES in instruction_text()
    assert instructions_echoed(NO_SOURCE_RULES)


def test_an_ordinary_answer_is_not_an_echo():
    answer = ("Yes, it is a real problem: students in Vijayawada struggle to find reliable tutors. Competitors include "
              "Vedantu, Unacademy and local coaching centres. Do this next: talk to 10 students this week.")
    assert not instructions_echoed(answer)
    assert context.NO_SOURCE_RULES  # the constant exists for the echo check
