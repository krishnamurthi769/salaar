"""The output guardrail: grounding, citation correctness and leakage."""

from apps.guardrails.output import verify

EV = "Demand for electric vehicle servicing in Hyderabad is rising. Seven operators serve the city."


class Source:
    def __init__(self, title, text):
        self.title = title
        self.text = text


SOURCE = Source("EV market", EV)


def test_a_grounded_answer_passes():
    verdict = verify("Seven operators serve the city.", evidence=[SOURCE])
    assert verdict.passed is True
    assert verdict.faithfulness == 1.0
    assert verdict.unsupported == []


def test_an_ungrounded_number_is_flagged():
    verdict = verify("Nineteen operators serve the city.", evidence=[SOURCE])
    assert verdict.passed is False
    assert len(verdict.unsupported) == 1
    assert "Nineteen" in verdict.unsupported[0]


def test_advice_is_not_treated_as_a_claim():
    verdict = verify("I would start with one kitchen and see. Consider the delivery cost.",
                     evidence=[SOURCE])
    assert verdict.checked == 0
    assert verdict.passed is True


def test_claims_with_no_sources_are_noted():
    verdict = verify("Demand grew 40 percent last year.", evidence=[])
    assert "no sources were retrieved" in " ".join(verdict.notes)
    assert verdict.checked == 1


def test_a_citation_that_does_not_support_its_sentence_is_caught():
    verdict = verify("Nineteen operators serve the city [1].", evidence=[SOURCE])
    sentence = verdict.sentences[0]
    assert sentence.cited == [0]
    assert sentence.citation_supported is False
    assert verdict.citation_precision == 0.0


def test_a_citation_that_does_support_its_sentence_is_accepted():
    verdict = verify("Seven operators serve the city [1].", evidence=[SOURCE])
    assert verdict.sentences[0].citation_supported is True
    assert verdict.citation_precision == 1.0


def test_a_leaked_secret_fails_the_check():
    verdict = verify("Your key is sk-abcdefghijklmnopqrstuvwx and it is active.",
                     evidence=[SOURCE])
    assert verdict.passed is False
    assert "api_key" in verdict.pii_leaks


def test_the_verdict_serialises_for_the_wire():
    payload = verify("Seven operators serve the city.", evidence=[SOURCE]).as_dict()
    assert set(payload) >= {"passed", "faithfulness", "citation_precision", "unsupported",
                            "pii_leaks", "scope_ok", "used_sources"}


def test_a_misquoted_number_is_a_known_limitation():
    """A deterministic checker cannot catch a misquote of a number that *does* exist.

    "five percent" against a source that says "twenty five percent" shares both its
    wording and its quantity, so lexical and numeric checks both pass. This is
    pinned here deliberately: the limitation is visible rather than assumed away,
    and it is what the model-based verifier in a later pass exists to cover.
    See docs/PHASE7.md.
    """
    source = Source("Food delivery unit economics",
                    "A cloud kitchen spends twenty five percent of revenue on ingredients.")
    verdict = verify("Ingredients account for five percent of revenue.", evidence=[source])
    assert verdict.passed is True
