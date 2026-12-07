"""
DifficultyPolicy unit tests — pure unit tests, no DB, no InterviewEngine.
Covers the 10 scenarios required for this milestone.
"""

import pytest

from services.difficulty_policy import (
    DifficultyPolicy,
    PerformanceSignals,
    DifficultyLevel,
    DecisionType,
)


@pytest.fixture
def policy():
    return DifficultyPolicy()


# ---------------------------------------------------------------------------
# 1. Strong performance
# ---------------------------------------------------------------------------
def test_strong_performance_recommends_hard(policy):
    decision = policy.decide(PerformanceSignals(latest_score=9))
    assert decision.target_difficulty == DifficultyLevel.HARD


# ---------------------------------------------------------------------------
# 2. Acceptable performance
# ---------------------------------------------------------------------------
def test_acceptable_performance_recommends_medium(policy):
    decision = policy.decide(PerformanceSignals(latest_score=6))
    assert decision.target_difficulty == DifficultyLevel.MEDIUM


# ---------------------------------------------------------------------------
# 3. Weak performance
# ---------------------------------------------------------------------------
def test_weak_performance_recommends_easy(policy):
    decision = policy.decide(PerformanceSignals(latest_score=2))
    assert decision.target_difficulty == DifficultyLevel.EASY


# ---------------------------------------------------------------------------
# 4. Minimum difficulty boundary
# ---------------------------------------------------------------------------
def test_minimum_difficulty_boundary_holds_at_easy(policy):
    decision = policy.decide(
        PerformanceSignals(latest_score=0, previous_difficulty=DifficultyLevel.EASY)
    )
    assert decision.target_difficulty == DifficultyLevel.EASY
    assert decision.decision == DecisionType.HOLD


# ---------------------------------------------------------------------------
# 5. Maximum difficulty boundary
# ---------------------------------------------------------------------------
def test_maximum_difficulty_boundary_holds_at_hard(policy):
    decision = policy.decide(
        PerformanceSignals(latest_score=10, previous_difficulty=DifficultyLevel.HARD)
    )
    assert decision.target_difficulty == DifficultyLevel.HARD
    assert decision.decision == DecisionType.HOLD
    # V1 must never recommend EXPERT, even for a perfect score.
    assert decision.target_difficulty != DifficultyLevel.EXPERT


# ---------------------------------------------------------------------------
# 6. Same performance at different current difficulties
# ---------------------------------------------------------------------------
def test_same_score_different_previous_difficulty_yields_different_decision_type(policy):
    score = 6  # maps to MEDIUM regardless of previous difficulty

    from_easy = policy.decide(
        PerformanceSignals(latest_score=score, previous_difficulty=DifficultyLevel.EASY)
    )
    from_medium = policy.decide(
        PerformanceSignals(latest_score=score, previous_difficulty=DifficultyLevel.MEDIUM)
    )
    from_hard = policy.decide(
        PerformanceSignals(latest_score=score, previous_difficulty=DifficultyLevel.HARD)
    )

    # Target difficulty is the same in all three cases...
    assert from_easy.target_difficulty == DifficultyLevel.MEDIUM
    assert from_medium.target_difficulty == DifficultyLevel.MEDIUM
    assert from_hard.target_difficulty == DifficultyLevel.MEDIUM

    # ...but the decision TYPE correctly reflects direction of travel.
    assert from_easy.decision == DecisionType.INCREASE
    assert from_medium.decision == DecisionType.HOLD
    assert from_hard.decision == DecisionType.DECREASE


# ---------------------------------------------------------------------------
# 7. Invalid/missing signal handling
# ---------------------------------------------------------------------------
def test_missing_score_holds_with_low_confidence(policy):
    decision = policy.decide(
        PerformanceSignals(latest_score=None, previous_difficulty=DifficultyLevel.MEDIUM)
    )
    assert decision.decision == DecisionType.HOLD
    assert decision.target_difficulty == DifficultyLevel.MEDIUM  # holds at previous
    assert decision.confidence < 0.5
    assert "missing" in decision.evidence[0].lower()


def test_missing_score_and_missing_previous_defaults_to_medium(policy):
    decision = policy.decide(PerformanceSignals(latest_score=None, previous_difficulty=None))
    assert decision.target_difficulty == DifficultyLevel.MEDIUM
    assert decision.decision == DecisionType.HOLD


# ---------------------------------------------------------------------------
# 8. Deterministic repeated input
# ---------------------------------------------------------------------------
def test_repeated_identical_input_yields_identical_output(policy):
    signals = PerformanceSignals(
        latest_score=7,
        previous_difficulty=DifficultyLevel.MEDIUM,
        recent_scores=[6, 7, 5],
        topic="Python",
        historical_topic_weak_count=2,
        followup_asked=True,
        followup_score=4,
    )
    first = policy.decide(signals)
    second = policy.decide(signals)
    assert first == second


# ---------------------------------------------------------------------------
# 9. Confidence / evidence output
# ---------------------------------------------------------------------------
def test_confidence_lower_at_threshold_boundary_than_at_extreme(policy):
    at_boundary = policy.decide(PerformanceSignals(latest_score=5))  # exactly the medium threshold
    at_extreme = policy.decide(PerformanceSignals(latest_score=10))  # far from any boundary

    assert 0.0 <= at_boundary.confidence <= 1.0
    assert 0.0 <= at_extreme.confidence <= 1.0
    assert at_boundary.confidence < at_extreme.confidence


def test_evidence_surfaces_collected_but_unused_signals_honestly(policy):
    decision = policy.decide(
        PerformanceSignals(
            latest_score=6,
            topic="SQL",
            recent_scores=[4, 5],
            historical_topic_weak_count=3,
            followup_asked=True,
            followup_score=3,
        )
    )
    evidence_text = " | ".join(decision.evidence)
    assert "topic=SQL" in evidence_text
    assert "recent_scores=[4, 5]" in evidence_text
    assert "historical_topic_weak_count=3" in evidence_text
    assert "followup_asked=True" in evidence_text
    # Every collected-but-unused signal must say so explicitly.
    assert evidence_text.count("not yet used") >= 4
    assert decision.policy_version in evidence_text


# ---------------------------------------------------------------------------
# 10. Legacy threshold compatibility
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "score,expected",
    [
        (0, DifficultyLevel.EASY),
        (4, DifficultyLevel.EASY),
        (5, DifficultyLevel.MEDIUM),
        (7, DifficultyLevel.MEDIUM),
        (8, DifficultyLevel.HARD),
        (10, DifficultyLevel.HARD),
    ],
)
def test_legacy_threshold_compatibility(policy, score, expected):
    """Must match the exact 8/5 thresholds InterviewEngine used to apply
    inline, since this milestone's compatibility requirement is that V1
    is a faithful, isolated relocation of that rule — not a behavior
    change — while everything AROUND it (the contract, the evidence, the
    extension points) is new."""
    decision = policy.decide(PerformanceSignals(latest_score=score))
    assert decision.target_difficulty == expected


def test_policy_version_is_labeled_as_legacy_fallback(policy):
    decision = policy.decide(PerformanceSignals(latest_score=7))
    assert "legacy" in decision.policy_version.lower()
