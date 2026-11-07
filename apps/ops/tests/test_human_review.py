import pytest
from apps.ops.human_review import (
    DoubleBlindCaseEvaluator,
    ReviewerAssessment,
    STATUS_PENDING,
    STATUS_NEEDS_ADJUDICATION,
    STATUS_ADJUDICATED,
    STATUS_VERIFIED,
)


def test_initial_state_pending():
    evaluator = DoubleBlindCaseEvaluator(
        case_id="kn_retail_01",
        scenario_title="Kirana Store GST",
        language_code="kn-IN",
    )
    assert evaluator.get_status() == STATUS_PENDING
    scores = evaluator.get_consensus_scores()
    assert scores["status"] == STATUS_PENDING
    assert scores["naturalness"] is None


def test_single_review_still_pending():
    evaluator = DoubleBlindCaseEvaluator(
        case_id="kn_retail_01",
        scenario_title="Kirana Store GST",
        language_code="kn-IN",
    )
    rev_a = ReviewerAssessment(
        reviewer_id="rev_01",
        language_code="kn-IN",
        intent_accuracy=0.9,
        factual_accuracy=0.95,
        naturalness=4.5,
        regional_terms_preserved=0.9,
        calculation_correctness=1.0,
        task_usefulness=4.5,
    )
    evaluator.add_review(rev_a)
    assert evaluator.get_status() == STATUS_PENDING


def test_concordant_double_blind_verified():
    evaluator = DoubleBlindCaseEvaluator(
        case_id="te_cloud_01",
        scenario_title="Cloud Kitchen FSSAI",
        language_code="te-IN",
    )
    rev_a = ReviewerAssessment(
        reviewer_id="rev_01",
        language_code="te-IN",
        intent_accuracy=0.95,
        factual_accuracy=0.90,
        naturalness=4.5,
        regional_terms_preserved=0.90,
        calculation_correctness=1.0,
        task_usefulness=4.5,
    )
    rev_b = ReviewerAssessment(
        reviewer_id="rev_02",
        language_code="te-IN",
        intent_accuracy=0.92,
        factual_accuracy=0.88,
        naturalness=4.0,
        regional_terms_preserved=0.85,
        calculation_correctness=1.0,
        task_usefulness=4.0,
    )
    evaluator.add_review(rev_a)
    evaluator.add_review(rev_b)

    assert evaluator.get_status() == STATUS_VERIFIED
    scores = evaluator.get_consensus_scores()
    assert scores["status"] == STATUS_VERIFIED
    assert scores["naturalness"] == 4.25
    assert scores["task_usefulness"] == 4.25
    assert scores["intent_accuracy"] == 0.935


def test_discrepancy_triggers_adjudication():
    evaluator = DoubleBlindCaseEvaluator(
        case_id="hi_fin_01",
        scenario_title="MSME Mudra Loan",
        language_code="hi-IN",
    )
    rev_a = ReviewerAssessment(
        reviewer_id="rev_01",
        language_code="hi-IN",
        intent_accuracy=0.95,
        factual_accuracy=0.90,
        naturalness=5.0,
        regional_terms_preserved=0.90,
        calculation_correctness=1.0,
        task_usefulness=5.0,
    )
    # rev_b gives 2.0 on naturalness (delta = 3.0 > 1.5)
    rev_b = ReviewerAssessment(
        reviewer_id="rev_02",
        language_code="hi-IN",
        intent_accuracy=0.90,
        factual_accuracy=0.85,
        naturalness=2.0,
        regional_terms_preserved=0.80,
        calculation_correctness=1.0,
        task_usefulness=2.5,
    )
    evaluator.add_review(rev_a)
    evaluator.add_review(rev_b)

    assert evaluator.get_status() == STATUS_NEEDS_ADJUDICATION

    # Senior adjudicator resolves
    adjudicator = ReviewerAssessment(
        reviewer_id="senior_adj_01",
        language_code="hi-IN",
        intent_accuracy=0.92,
        factual_accuracy=0.88,
        naturalness=3.5,
        regional_terms_preserved=0.85,
        calculation_correctness=1.0,
        task_usefulness=3.5,
        feedback_notes="Naturalness was acceptable though phrasing was slightly formal Hindi rather than conversational.",
    )
    evaluator.add_adjudication(adjudicator)
    assert evaluator.get_status() == STATUS_ADJUDICATED
    scores = evaluator.get_consensus_scores()
    assert scores["status"] == STATUS_ADJUDICATED
    assert scores["naturalness"] == 3.5
