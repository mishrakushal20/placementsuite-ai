"""
WeaknessClassifier unit tests — pure classifier tests, no DB, no
InterviewEngine. DB-backed persistence/isolation/no-mutation tests live
in test_interview_engine.py alongside the other engine-integration
tests (same split as the Evaluation/Evidence milestone).
"""

import pytest

from services.evaluation_models import (
    AvailabilityStatus,
    DimensionName,
    DimensionScore,
    EvaluationResult,
    EvidenceItem,
    EvidenceType,
)
from services.weakness_classifier import (
    WeaknessClassifier,
    WeaknessSignalSource,
    SignalClassification,
    resolve_conservative_topic,
)


@pytest.fixture
def classifier():
    return WeaknessClassifier()


def _make_evaluation(
    concept_coverage=None,
    relevance=None,
    structure=None,
    technical_correctness_deferred=True,
    evidence=None,
):
    """Builds a minimal EvaluationResult with only the dimensions this
    test needs set to AVAILABLE; everything else DEFERRED, matching how
    LegacyEvaluationStrategy actually behaves."""
    dimensions = {}

    def _dim(name, value):
        if value is None:
            return DimensionScore(name=name, status=AvailabilityStatus.DEFERRED, value=None, rationale="test")
        return DimensionScore(name=name, status=AvailabilityStatus.AVAILABLE, value=value, rationale="test")

    dimensions[DimensionName.CONCEPT_COVERAGE] = _dim(DimensionName.CONCEPT_COVERAGE, concept_coverage)
    dimensions[DimensionName.RELEVANCE] = _dim(DimensionName.RELEVANCE, relevance)
    dimensions[DimensionName.STRUCTURE] = _dim(DimensionName.STRUCTURE, structure)

    if technical_correctness_deferred:
        dimensions[DimensionName.TECHNICAL_CORRECTNESS] = DimensionScore(
            name=DimensionName.TECHNICAL_CORRECTNESS,
            status=AvailabilityStatus.DEFERRED,
            value=None,
            rationale="never available in V1",
        )

    return EvaluationResult(
        strategy_name="LegacyEvaluationStrategy",
        overall_score=5,
        feedback="test feedback",
        dimensions=dimensions,
        evidence=evidence or [],
    )


# ---------------------------------------------------------------------------
# 1. Strong concept coverage -> evidence-backed strength
# ---------------------------------------------------------------------------
def test_strong_concept_coverage_yields_strength(classifier):
    evaluation = _make_evaluation(concept_coverage=0.9)
    decisions = classifier.classify(evaluation, topic="Python")

    coverage_decisions = [d for d in decisions if d.source == WeaknessSignalSource.CONCEPT_COVERAGE]
    assert len(coverage_decisions) == 1
    assert coverage_decisions[0].classification == SignalClassification.STRENGTH
    assert coverage_decisions[0].evidence_value == 0.9
    assert coverage_decisions[0].confidence_basis == "heuristic"


# ---------------------------------------------------------------------------
# 2. Weak concept coverage -> evidence-backed weakness
# ---------------------------------------------------------------------------
def test_weak_concept_coverage_yields_weakness(classifier):
    evaluation = _make_evaluation(concept_coverage=0.1)
    decisions = classifier.classify(evaluation, topic="SQL")

    coverage_decisions = [d for d in decisions if d.source == WeaknessSignalSource.CONCEPT_COVERAGE]
    assert len(coverage_decisions) == 1
    assert coverage_decisions[0].classification == SignalClassification.WEAKNESS
    assert coverage_decisions[0].topic == "SQL"


# ---------------------------------------------------------------------------
# 3. Relevant but insufficient answer
# ---------------------------------------------------------------------------
def test_relevant_but_insufficient_answer_yields_disagreeing_decisions(classifier):
    # High relevance (topically on point) but low concept coverage
    # (didn't actually cover the expected concepts) — two separate,
    # honest, disagreeing decisions, not one blended verdict.
    evaluation = _make_evaluation(concept_coverage=0.1, relevance=0.85)
    decisions = classifier.classify(evaluation, topic="Python")

    by_source = {d.source: d for d in decisions}
    assert by_source[WeaknessSignalSource.RELEVANCE].classification == SignalClassification.STRENGTH
    assert by_source[WeaknessSignalSource.CONCEPT_COVERAGE].classification == SignalClassification.WEAKNESS


# ---------------------------------------------------------------------------
# 4. Irrelevant answer
# ---------------------------------------------------------------------------
def test_irrelevant_answer_yields_weakness_on_relevance(classifier):
    evaluation = _make_evaluation(relevance=0.05)
    decisions = classifier.classify(evaluation, topic=None)

    relevance_decisions = [d for d in decisions if d.source == WeaknessSignalSource.RELEVANCE]
    assert len(relevance_decisions) == 1
    assert relevance_decisions[0].classification == SignalClassification.WEAKNESS


# ---------------------------------------------------------------------------
# 5. Unknown topic
# ---------------------------------------------------------------------------
def test_unknown_topic_is_preserved_as_none_not_fabricated():
    assert resolve_conservative_topic("Explain how databases scale under load.") is None
    assert resolve_conservative_topic("Tell me about your favorite hobby.") is None
    # Known topics still resolve.
    assert resolve_conservative_topic("Explain how Python decorators work.") == "Python"


def test_decisions_with_unknown_topic_have_session_scope_not_persistent(classifier):
    evaluation = _make_evaluation(concept_coverage=0.9)
    decisions = classifier.classify(evaluation, topic=None)

    assert len(decisions) >= 1
    for decision in decisions:
        assert decision.topic is None
        assert decision.persistence_scope == "session"


def test_decisions_with_known_topic_have_persistent_scope(classifier):
    evaluation = _make_evaluation(concept_coverage=0.9)
    decisions = classifier.classify(evaluation, topic="Python")

    for decision in decisions:
        assert decision.topic == "Python"
        assert decision.persistence_scope == "persistent"


# ---------------------------------------------------------------------------
# 6. Missing evaluation evidence
# ---------------------------------------------------------------------------
def test_missing_dimensions_entirely_yields_no_decisions(classifier):
    evaluation = EvaluationResult(
        strategy_name="EmptyStrategy",
        overall_score=0,
        feedback="",
        dimensions={},  # nothing at all
        evidence=[],
    )
    decisions = classifier.classify(evaluation, topic=None)
    assert decisions == []


def test_available_dimension_with_no_value_yields_unknown_classification(classifier):
    # A malformed-but-AVAILABLE dimension (shouldn't happen with the real
    # strategy, but the classifier must handle it without fabricating a
    # value).
    malformed = DimensionScore(
        name=DimensionName.CONCEPT_COVERAGE,
        status=AvailabilityStatus.AVAILABLE,
        value=None,
        rationale="malformed for this test",
    )
    evaluation = EvaluationResult(
        strategy_name="Test",
        overall_score=5,
        feedback="",
        dimensions={DimensionName.CONCEPT_COVERAGE: malformed},
        evidence=[],
    )
    decisions = classifier.classify(evaluation, topic=None)
    assert len(decisions) == 1
    assert decisions[0].classification == SignalClassification.UNKNOWN


# ---------------------------------------------------------------------------
# 7. DEFERRED evaluation dimension cannot become a weakness claim
# ---------------------------------------------------------------------------
def test_deferred_dimension_never_produces_a_decision(classifier):
    evaluation = _make_evaluation(concept_coverage=0.9, relevance=None, structure=None)
    decisions = classifier.classify(evaluation, topic="Python")

    sources_present = {d.source for d in decisions}
    assert WeaknessSignalSource.CONCEPT_COVERAGE in sources_present
    assert WeaknessSignalSource.RELEVANCE not in sources_present
    assert WeaknessSignalSource.STRUCTURE not in sources_present

    # And a dimension this classifier doesn't even define a source for
    # (e.g. TECHNICAL_CORRECTNESS, always DEFERRED in V1) can never leak
    # into a decision no matter what.
    for decision in decisions:
        assert "technical_correctness" not in decision.source.value


# ---------------------------------------------------------------------------
# 8. Repeated signals can be persisted independently
# ---------------------------------------------------------------------------
def test_multiple_classify_calls_produce_independent_decision_objects(classifier):
    evaluation = _make_evaluation(concept_coverage=0.9)
    first_call = classifier.classify(evaluation, topic="Python", question_id=1)
    second_call = classifier.classify(evaluation, topic="Python", question_id=2)

    assert first_call[0].question_id == 1
    assert second_call[0].question_id == 2
    assert first_call[0] is not second_call[0]


# ---------------------------------------------------------------------------
# 9. Cross-user isolation — see test_interview_engine.py for the
# DB-backed version; this is the identifier-plumbing check at the
# classifier level.
# ---------------------------------------------------------------------------
def test_identifiers_are_carried_through_unchanged(classifier):
    evaluation = _make_evaluation(concept_coverage=0.9)
    decisions = classifier.classify(
        evaluation, topic="Python",
        question_id=42, evaluation_id=7, session_id=3, user_id=99,
    )
    for decision in decisions:
        assert decision.question_id == 42
        assert decision.evaluation_id == 7
        assert decision.session_id == 3
        assert decision.user_id == 99


# ---------------------------------------------------------------------------
# 10. Legacy UserWeakArea compatibility — see test_interview_engine.py
# for the DB-backed proof that UserWeakArea rows are still written
# unchanged alongside the new WeaknessSignal rows.
# ---------------------------------------------------------------------------
def test_resolve_conservative_topic_never_returns_general_fallback():
    """Distinct from weakness_service.extract_topic(), which returns
    "General" for anything unmatched. This layer must never do that."""
    result = resolve_conservative_topic("What is the time complexity of this algorithm?")
    assert result != "General"
    assert result is None


# ---------------------------------------------------------------------------
# 11. No mutation of InterviewSession state by weakness service — see
# test_interview_engine.py for the DB-backed version (this classifier
# has no DB access at all, so there's nothing to check for mutation
# here beyond confirming the classifier's dataclass output doesn't
# reference session/question ORM objects it could mutate).
# ---------------------------------------------------------------------------
def test_classifier_never_receives_or_returns_orm_objects(classifier):
    evaluation = _make_evaluation(concept_coverage=0.9)
    decisions = classifier.classify(evaluation, topic="Python", session_id=1, user_id=1)
    for decision in decisions:
        # Only plain identifiers (ints/strings), never live ORM objects
        # the classifier could mutate.
        assert isinstance(decision.session_id, int)
        assert isinstance(decision.user_id, int)


# ---------------------------------------------------------------------------
# 12. Deterministic classification for identical evidence
# ---------------------------------------------------------------------------
def test_classification_is_deterministic_for_identical_input(classifier):
    evaluation = _make_evaluation(concept_coverage=0.42, relevance=0.77, structure=1.0)

    first = classifier.classify(evaluation, topic="Python", question_id=1, session_id=1, user_id=1)
    second = classifier.classify(evaluation, topic="Python", question_id=1, session_id=1, user_id=1)

    assert len(first) == len(second)
    for a, b in zip(first, second):
        assert a.source == b.source
        assert a.classification == b.classification
        assert a.reason == b.reason
        assert a.evidence_value == b.evidence_value
        assert a.confidence == b.confidence
