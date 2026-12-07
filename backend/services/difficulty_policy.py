"""
DifficultyPolicy — decides a RECOMMENDED next difficulty from performance
signals. It does not touch the database, does not select questions, does
not create follow-ups, and does not advance the interview. InterviewEngine
remains the only thing that acts on a decision.

This module deliberately separates two concepts that the old inline
"_next_difficulty" logic conflated:

  PerformanceSignals  — what we actually know right now. Some fields are
                         real and populated today; others are explicit,
                         documented extension points that stay None until
                         a future milestone (Evaluation/Evidence engine)
                         can actually supply them. Nothing here is
                         fabricated to look more sophisticated than the
                         system currently is.

  DifficultyPolicy     — how those signals turn into a decision. V1's
                         policy is a deterministic threshold rule (see
                         "V1 policy" below) that only actually looks at
                         one signal (latest_score). That's an honest
                         limitation, not a hidden one: the decision's
                         own `reason`/`evidence` say so explicitly, and
                         every other collected signal is documented as
                         collected-for-future-use rather than silently
                         ignored.

See docs/DIFFICULTY_POLICY.md for the full design rationale, and
docs/ARCHITECTURE.md for how this fits into the InterviewEngine flow.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


# ---------------------------------------------------------------------------
# Difficulty levels
# ---------------------------------------------------------------------------

class DifficultyLevel(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"
    # Reserved for the future Question Engine milestone. The current
    # QuestionBank data and all existing question-selection code only
    # ever use easy/medium/hard, so V1's policy never outputs EXPERT —
    # doing so would recommend a difficulty no question in the pool can
    # satisfy. It's defined here so the enum shape matches the product
    # documentation and doesn't need to change again when Expert
    # questions actually exist.
    EXPERT = "expert"


# Ordering used to compare two difficulty levels (increase/decrease/hold).
# EXPERT is included for future-readiness but is unreachable in V1.
_DIFFICULTY_ORDER = [
    DifficultyLevel.EASY,
    DifficultyLevel.MEDIUM,
    DifficultyLevel.HARD,
    DifficultyLevel.EXPERT,
]


class DecisionType(str, Enum):
    INCREASE = "increase"
    DECREASE = "decrease"
    HOLD = "hold"


# ---------------------------------------------------------------------------
# Signals — separate from policy. See module docstring.
# ---------------------------------------------------------------------------

@dataclass
class PerformanceSignals:
    """Everything DifficultyPolicy is given to reason about. Fields are
    grouped into what's real today vs. explicit extension points.

    AVAILABLE TODAY (populated by InterviewEngine from data that actually
    exists in the current schema):
    """

    # The just-evaluated answer's blended score (0-10), from
    # EvaluationService. This is the ONLY signal V1's policy actually
    # uses in its decision — see `DifficultyPolicy.decide`.
    latest_score: Optional[int] = None

    # The difficulty of the question that was just answered. Used to
    # compute decision_type (increase/decrease/hold) and to enforce the
    # min/max difficulty boundaries.
    previous_difficulty: Optional[DifficultyLevel] = None

    # Scores of prior primary questions in this session, most recent
    # first (derived from InterviewQuestion rows). Real data, currently
    # collected but NOT used by V1's decision math — seam for a future
    # policy version that smooths over recent history instead of
    # reacting to a single answer (see docs/DIFFICULTY_POLICY.md,
    # "Decision stability").
    recent_scores: List[int] = field(default_factory=list)

    # Topic of the just-answered question (services.weakness_service
    # .extract_topic — a keyword-based classifier today, not a real NLP
    # topic model). Real data, collected but not used by V1.
    topic: Optional[str] = None

    # How many past UserWeakArea rows exist for this exact topic. This
    # is a REAL but PARTIAL signal: UserWeakArea only logs an entry when
    # a past answer scored below 5, so this undercounts topic exposure
    # (it has no record of past *strong* answers on the same topic) and
    # is not a true mastery estimate. Collected but not used by V1.
    historical_topic_weak_count: Optional[int] = None

    # Whether a follow-up was asked for the primary question this
    # decision follows, and its score if it was answered. Real data
    # when present. Collected but not used by V1.
    followup_asked: bool = False
    followup_score: Optional[int] = None

    # ------------------------------------------------------------------
    # NOT AVAILABLE TODAY — explicit extension points.
    #
    # These fields exist so the *interface* already matches what the
    # documentation's adaptive-difficulty vision needs, without
    # pretending the current EvaluationService produces them. It
    # doesn't: evaluate_answer() returns one blended score and a
    # feedback string, not per-dimension sub-scores. These stay None
    # until the Evaluation/Evidence Engine milestone actually populates
    # them, at which point DifficultyPolicy can start using them without
    # InterviewEngine or its callers changing shape.
    # ------------------------------------------------------------------

    conceptual_understanding: Optional[float] = None   # 0-1, future Evaluation Engine
    technical_depth: Optional[float] = None             # 0-1, future Evaluation Engine
    completeness: Optional[float] = None                # 0-1, future Evaluation Engine
    communication: Optional[float] = None               # 0-1, future Evaluation Engine
    consistency: Optional[float] = None                 # 0-1, future Evidence system (cross-answer)
    topic_mastery_estimate: Optional[float] = None      # 0-1, future Evidence system (full history, not just weak log)


# ---------------------------------------------------------------------------
# Decision contract
# ---------------------------------------------------------------------------

@dataclass
class DifficultyDecision:
    target_difficulty: DifficultyLevel
    previous_difficulty: Optional[DifficultyLevel]
    decision: DecisionType
    reason: str
    evidence: List[str]
    confidence: float  # 0.0-1.0
    policy_version: str


# ---------------------------------------------------------------------------
# The policy
# ---------------------------------------------------------------------------

class DifficultyPolicy:
    """Pure decision logic. No DB access, no side effects, safe to call
    as many times as you like with the same input and get the same
    output (see test_deterministic_repeated_input).

    InterviewEngine's job: collect a PerformanceSignals, call decide(),
    persist the DifficultyDecision as part of its transition event, and
    act on target_difficulty. This class's job stops at returning the
    decision.
    """

    POLICY_VERSION = "v1-legacy-threshold-fallback"

    MIN_DIFFICULTY = DifficultyLevel.EASY
    MAX_DIFFICULTY = DifficultyLevel.HARD  # V1 never recommends EXPERT — see DifficultyLevel.EXPERT docstring.

    # ------------------------------------------------------------------
    # Legacy thresholds — isolated here, not spread through the codebase.
    #
    # This is *exactly* the old inline "score >= 8 -> hard, >= 5 ->
    # medium, else easy" rule that used to live in
    # InterviewEngine._next_difficulty. It is retained as the V1
    # decision rule because the current system genuinely only has one
    # real per-answer signal (a blended 0-10 score) — a more
    # sophisticated rule would have to invent precision the evaluation
    # layer doesn't produce yet. It is explicitly documented as a
    # fallback, not presented as an evidence-driven policy.
    # ------------------------------------------------------------------
    _LEGACY_HARD_THRESHOLD = 8
    _LEGACY_MEDIUM_THRESHOLD = 5

    def decide(self, signals: PerformanceSignals) -> DifficultyDecision:
        previous = signals.previous_difficulty

        if signals.latest_score is None:
            # Invalid/missing signal handling: no score to reason about.
            # Fall back to MEDIUM (a neutral default) rather than
            # guessing increase/decrease, and say so plainly with low
            # confidence rather than a confident-looking number.
            target = previous or DifficultyLevel.MEDIUM
            return DifficultyDecision(
                target_difficulty=target,
                previous_difficulty=previous,
                decision=DecisionType.HOLD,
                reason=(
                    "No score signal was available for this decision "
                    "(latest_score is missing). Holding at the current "
                    "difficulty rather than guessing a direction."
                ),
                evidence=["latest_score: missing"],
                confidence=0.2,
                policy_version=self.POLICY_VERSION,
            )

        target = self._legacy_threshold_target(signals.latest_score)
        target = self._clamp(target)

        decision_type = self._decision_type(previous, target)
        confidence = self._confidence(signals.latest_score)

        evidence = [
            f"latest_score={signals.latest_score}/10 "
            f"(single blended score from EvaluationService; this is the "
            f"only signal {self.POLICY_VERSION} uses in its decision)",
        ]
        if previous is not None:
            evidence.append(f"previous_difficulty={previous.value}")

        # Collected-but-unused signals are still surfaced in evidence,
        # clearly marked as such, rather than silently dropped — so a
        # reader of a persisted decision can see what context existed
        # at decision time even though V1 didn't act on it yet.
        if signals.recent_scores:
            evidence.append(
                f"recent_scores={signals.recent_scores} "
                f"(collected, not yet used by {self.POLICY_VERSION})"
            )
        if signals.topic:
            evidence.append(
                f"topic={signals.topic} "
                f"(collected, not yet used by {self.POLICY_VERSION})"
            )
        if signals.historical_topic_weak_count is not None:
            evidence.append(
                f"historical_topic_weak_count={signals.historical_topic_weak_count} "
                f"(partial signal — only counts past weak answers, not a full "
                f"mastery estimate; collected, not yet used by {self.POLICY_VERSION})"
            )
        if signals.followup_asked:
            evidence.append(
                f"followup_asked=True, followup_score={signals.followup_score} "
                f"(collected, not yet used by {self.POLICY_VERSION})"
            )

        reason = (
            f"Legacy threshold policy ({self.POLICY_VERSION}): "
            f"score {signals.latest_score} maps to '{target.value}' "
            f"(>= {self._LEGACY_HARD_THRESHOLD} -> hard, "
            f">= {self._LEGACY_MEDIUM_THRESHOLD} -> medium, else easy)."
        )

        return DifficultyDecision(
            target_difficulty=target,
            previous_difficulty=previous,
            decision=decision_type,
            reason=reason,
            evidence=evidence,
            confidence=confidence,
            policy_version=self.POLICY_VERSION,
        )

    # ------------------------------------------------------------------
    # Internal helpers — private, so a future policy version can change
    # everything below without touching the public decide() contract.
    # ------------------------------------------------------------------

    def _legacy_threshold_target(self, score: int) -> DifficultyLevel:
        if score >= self._LEGACY_HARD_THRESHOLD:
            return DifficultyLevel.HARD
        if score >= self._LEGACY_MEDIUM_THRESHOLD:
            return DifficultyLevel.MEDIUM
        return DifficultyLevel.EASY

    def _clamp(self, target: DifficultyLevel) -> DifficultyLevel:
        """V1's threshold rule can never actually produce EXPERT (it only
        maps to easy/medium/hard), but this seam is here so bounding
        logic lives in exactly one place if a future policy version's
        raw math could overshoot."""
        min_idx = _DIFFICULTY_ORDER.index(self.MIN_DIFFICULTY)
        max_idx = _DIFFICULTY_ORDER.index(self.MAX_DIFFICULTY)
        idx = _DIFFICULTY_ORDER.index(target)
        idx = max(min_idx, min(max_idx, idx))
        return _DIFFICULTY_ORDER[idx]

    @staticmethod
    def _decision_type(previous: Optional[DifficultyLevel], target: DifficultyLevel) -> DecisionType:
        if previous is None:
            return DecisionType.HOLD
        prev_idx = _DIFFICULTY_ORDER.index(previous)
        target_idx = _DIFFICULTY_ORDER.index(target)
        if target_idx > prev_idx:
            return DecisionType.INCREASE
        if target_idx < prev_idx:
            return DecisionType.DECREASE
        return DecisionType.HOLD

    def _confidence(self, score: int) -> float:
        """Deterministic, not learned: a score sitting exactly on a
        threshold boundary is the least certain case (a 1-point
        evaluation difference would have flipped the decision); a score
        at the extremes (0 or 10) is the most certain. This is a
        reasonable heuristic for a single-scalar signal, not a
        statistically calibrated probability — documented as such in
        docs/DIFFICULTY_POLICY.md.
        """
        distance_to_nearest_boundary = min(
            abs(score - self._LEGACY_MEDIUM_THRESHOLD),
            abs(score - self._LEGACY_HARD_THRESHOLD),
        )
        # 0 distance (right on a boundary) -> 0.4; far from any boundary -> up to 0.9.
        confidence = 0.4 + min(distance_to_nearest_boundary, 5) * 0.1
        return round(min(confidence, 0.9), 2)
