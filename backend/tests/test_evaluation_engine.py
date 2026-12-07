"""
Evaluation/Evidence unit tests — pure strategy tests (no DB, no
InterviewEngine) plus a compatibility check against the pre-milestone
evaluate_answer(). Persistence + cross-user isolation are covered in
test_interview_engine.py (test_evaluation_and_evidence_are_persisted,
test_evaluation_evidence_cross_user_isolation), since evidence
persistence is InterviewEngine's job, not the strategy's.
"""

import pytest

from services.evaluation_models import AvailabilityStatus, DimensionName
from services.evaluation_service import evaluate, evaluate_answer
from services.evaluation_strategies import LegacyEvaluationStrategy


@pytest.fixture
def strategy():
    return LegacyEvaluationStrategy()


# ---------------------------------------------------------------------------
# 1. Strong answer
# ---------------------------------------------------------------------------
def test_strong_answer_yields_high_score_and_matched_concepts(strategy):
    result = strategy.evaluate(
        "A python function is defined using def and can return a value",
        "python,function,def,return",
        "easy",
    )
    assert result.overall_score >= 8
    assert set(result.detected_concepts) == {"python", "function", "def", "return"}
    assert result.missing_concepts == []


# ---------------------------------------------------------------------------
# 2. Weak answer
# ---------------------------------------------------------------------------
def test_weak_answer_yields_low_score_and_missing_concepts(strategy):
    result = strategy.evaluate("not sure maybe something", "sql,join,table,query", "medium")
    assert result.overall_score < 5
    assert "sql" in result.missing_concepts
    assert result.detected_concepts == []


# ---------------------------------------------------------------------------
# 3. Short valid answer
# ---------------------------------------------------------------------------
def test_short_valid_answer_is_still_evaluated(strategy):
    result = strategy.evaluate("An api endpoint responds", "api,endpoint,request,response", "easy")
    assert result.evaluated is True
    assert isinstance(result.overall_score, int)
    # Real signal computed, not a rejection
    assert result.dimensions[DimensionName.CONCEPT_COVERAGE].status == AvailabilityStatus.AVAILABLE


# ---------------------------------------------------------------------------
# 4. Invalid/gibberish answer
# ---------------------------------------------------------------------------
def test_gibberish_answer_still_produces_a_structured_result(strategy):
    # Note: InterviewEngine intercepts gibberish/meaningless answers
    # BEFORE calling the evaluator (see interview_engine.py) — this test
    # only verifies the strategy itself degrades gracefully if it ever
    # is given such input directly, rather than crashing.
    result = strategy.evaluate("xkjqzwplm", "python,function", "easy")
    assert result.overall_score == 0
    assert result.missing_concepts == ["python", "function"]


# ---------------------------------------------------------------------------
# 5. Keyword match
# ---------------------------------------------------------------------------
def test_keyword_match_evidence_is_recorded(strategy):
    result = strategy.evaluate("sql join query", "sql,join,table,query", "easy")
    keyword_evidence = [e for e in result.evidence if e.evidence_type.value == "keyword_match"]
    assert len(keyword_evidence) == 1
    assert "3/4" in keyword_evidence[0].description


# ---------------------------------------------------------------------------
# 6. Semantic similarity
# ---------------------------------------------------------------------------
def test_semantic_similarity_evidence_and_relevance_dimension_are_recorded(strategy, monkeypatch):
    import services.evaluation_strategies as strat_mod
    monkeypatch.setattr(strat_mod, "get_similarity_score", lambda a, b: 0.9)

    result = strategy.evaluate("some answer text", "some,keywords", "easy")
    similarity_evidence = [e for e in result.evidence if e.evidence_type.value == "semantic_similarity"]
    assert len(similarity_evidence) == 1
    assert similarity_evidence[0].value == 0.9
    assert result.dimensions[DimensionName.RELEVANCE].value == 0.9
    assert result.dimensions[DimensionName.RELEVANCE].status == AvailabilityStatus.AVAILABLE


# ---------------------------------------------------------------------------
# 7. Topic mismatch
# ---------------------------------------------------------------------------
def test_topic_mismatch_is_recorded_as_evidence_and_improvement_area(strategy):
    # expected_keywords implies the "sql" topic; answer never engages with it.
    result = strategy.evaluate(
        "I like painting and hiking on weekends",
        "sql,join,table,query,database",
        "easy",
    )
    topic_evidence = [e for e in result.evidence if e.evidence_type.value == "topic_match"]
    assert len(topic_evidence) == 1
    assert topic_evidence[0].value == 0.0
    assert any("topic" in area.lower() for area in result.improvement_areas)


# ---------------------------------------------------------------------------
# 8. Missing concepts
# ---------------------------------------------------------------------------
def test_missing_concepts_are_listed_and_explained(strategy):
    result = strategy.evaluate("python is nice", "python,decorators,generators", "easy")
    assert "decorators" in result.missing_concepts
    assert "generators" in result.missing_concepts
    assert any("decorators" in area for area in result.improvement_areas)


# ---------------------------------------------------------------------------
# 9. Structured score output
# ---------------------------------------------------------------------------
def test_structured_output_shape(strategy):
    result = strategy.evaluate("python function def return", "python,function,def,return", "medium")
    assert result.strategy_name == "LegacyEvaluationStrategy"
    assert isinstance(result.overall_score, int)
    assert isinstance(result.feedback, str)
    assert isinstance(result.dimensions, dict)
    assert DimensionName.CONCEPT_COVERAGE in result.dimensions
    assert DimensionName.TECHNICAL_CORRECTNESS in result.dimensions
    # Honest limitation: correctness is never claimed by this strategy.
    assert result.dimensions[DimensionName.TECHNICAL_CORRECTNESS].status == AvailabilityStatus.DEFERRED
    assert result.dimensions[DimensionName.TECHNICAL_CORRECTNESS].value is None
    # And it must never silently claim conceptual understanding either.
    assert result.dimensions[DimensionName.CONCEPTUAL_UNDERSTANDING].status == AvailabilityStatus.DEFERRED


# ---------------------------------------------------------------------------
# 10. Confidence output
# ---------------------------------------------------------------------------
def test_confidence_is_present_and_bounded(strategy):
    with_keywords = strategy.evaluate("some answer", "a,b,c,d,e", "easy")
    without_keywords = strategy.evaluate("some answer", "", "easy")

    assert 0.0 <= with_keywords.confidence <= 1.0
    assert 0.0 <= without_keywords.confidence <= 1.0
    # More expected concepts to check against -> more informative match ratio.
    assert with_keywords.confidence > without_keywords.confidence


# ---------------------------------------------------------------------------
# 11. Legacy evaluator compatibility
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "answer,keywords,difficulty",
    [
        ("A python function is defined using def and can return a value", "python,function,def,return", "easy"),
        ("not sure maybe something", "sql,join,table,query", "medium"),
        ("xkjqzwplm", "", "easy"),
        ("short", "api,endpoint,request,response", "hard"),
        ("network protocol tcp ip", "network,protocol,ip,tcp", "medium"),
    ],
)
def test_evaluate_answer_legacy_wrapper_matches_structured_result(answer, keywords, difficulty):
    """evaluate_answer() (legacy tuple signature) must return exactly the
    same score/feedback as the strategy_name field's structured
    equivalent — it's a thin wrapper, not a second implementation."""
    score, feedback = evaluate_answer(answer, keywords, difficulty)
    structured = evaluate(answer, keywords, difficulty)
    assert score == structured.overall_score
    assert feedback == structured.feedback


# ---------------------------------------------------------------------------
# 12. Deterministic repeated evaluation
# ---------------------------------------------------------------------------
def test_repeated_evaluation_is_deterministic(strategy, monkeypatch):
    import services.evaluation_strategies as strat_mod
    monkeypatch.setattr(strat_mod, "get_similarity_score", lambda a, b: 0.6)

    first = strategy.evaluate("python function def return value", "python,function,def,return", "medium")
    second = strategy.evaluate("python function def return value", "python,function,def,return", "medium")

    assert first.overall_score == second.overall_score
    assert first.feedback == second.feedback
    assert first.detected_concepts == second.detected_concepts
    assert first.confidence == second.confidence
