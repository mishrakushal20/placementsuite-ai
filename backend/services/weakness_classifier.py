"""
WeaknessClassifier — turns an EvaluationResult's AVAILABLE dimensions
into structured, evidence-backed strength/weakness signals.

This module does not touch the database, does not select questions,
does not decide anything about interview flow, and does not mutate
InterviewSession/InterviewQuestion state. InterviewEngine remains the
only thing that persists a WeaknessDecision or acts on anything.

    Answer
      → EvaluationResult (previous milestone)
        → WeaknessClassifier.classify()
          → List[WeaknessDecision]
            → InterviewEngine persists each as a WeaknessSignal row

Three deliberate constraints, matching the milestone brief:

1. A DEFERRED (or missing) dimension NEVER produces a decision. There is
   nothing to classify if the evaluator never assessed it — not even an
   "unknown" placeholder, which could be misread as an attempted-but-
   inconclusive judgment. See `classify()`.

2. Topic attribution is conservative. `resolve_conservative_topic()`
   deliberately does NOT reuse `weakness_service.extract_topic()`'s
   `"General"` catch-all default — see docs/WEAKNESS_TRACKING_AUDIT.md
   for why that default is itself a fabricated topic, not a real
   classification. This function returns None instead.

3. Every classification is per-dimension, never a blended verdict. A
   "relevant but shallow" answer produces two separate decisions (one
   for relevance, one for concept coverage) that can disagree — that's
   more honest than forcing them into one number.

See docs/WEAKNESS_TRACKING.md for the full design rationale.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional

from services.evaluation_models import AvailabilityStatus, DimensionName, EvaluationResult, EvidenceType
from services.topic_taxonomy import TOPIC_PYTHON, TOPIC_SQL, TOPIC_MACHINE_LEARNING


class WeaknessSignalSource(str, Enum):
    """Which AVAILABLE evaluation dimension this signal is based on.
    Deliberately limited to the three dimensions LegacyEvaluationStrategy
    actually marks AVAILABLE today (see docs/EVALUATION_ENGINE.md) — this
    enum grows only as the evaluator grows, never ahead of it."""
    CONCEPT_COVERAGE = "concept_coverage"
    RELEVANCE = "relevance"
    STRUCTURE = "structure"


class SignalClassification(str, Enum):
    STRENGTH = "strength"
    WEAKNESS = "weakness"
    NEUTRAL = "neutral"
    # Reserved for a dimension that IS marked AVAILABLE but has no usable
    # value (a malformed-evaluator edge case) — distinct from a DEFERRED
    # dimension, which never reaches classify() at all. See classify().
    UNKNOWN = "unknown"


_SOURCE_TO_DIMENSION: Dict[WeaknessSignalSource, DimensionName] = {
    WeaknessSignalSource.CONCEPT_COVERAGE: DimensionName.CONCEPT_COVERAGE,
    WeaknessSignalSource.RELEVANCE: DimensionName.RELEVANCE,
    WeaknessSignalSource.STRUCTURE: DimensionName.STRUCTURE,
}

_SOURCE_TO_EVIDENCE_TYPE: Dict[WeaknessSignalSource, EvidenceType] = {
    WeaknessSignalSource.CONCEPT_COVERAGE: EvidenceType.KEYWORD_MATCH,
    WeaknessSignalSource.RELEVANCE: EvidenceType.SEMANTIC_SIMILARITY,
    WeaknessSignalSource.STRUCTURE: EvidenceType.SENTENCE_STRUCTURE,
}


@dataclass
class WeaknessDecision:
    source: WeaknessSignalSource
    classification: SignalClassification
    reason: str

    # The raw AVAILABLE dimension value that drove this classification
    # (0.0-1.0), and a pointer to the specific evidence item that
    # explains it — traceability, not just a number.
    evidence_value: Optional[float]
    evidence_description: Optional[str]

    # Heuristic, explicitly labeled as such — never presented as a
    # calibrated probability.
    confidence: float
    confidence_basis: str = "heuristic"

    # Conservative topic attribution — None when unknown/ambiguous,
    # never fabricated. See resolve_conservative_topic().
    topic: Optional[str] = None

    # Identifiers, so a persisted decision can always be traced back to
    # exactly what produced it.
    question_id: Optional[int] = None
    evaluation_id: Optional[int] = None
    session_id: Optional[int] = None
    user_id: Optional[int] = None

    # "persistent" = eligible for cross-session, topic-keyed aggregation
    # (requires a known topic). "session" = recorded, but not something
    # a future engine should aggregate by topic, since there isn't one.
    persistence_scope: str = "session"


def resolve_conservative_topic(question_text: str) -> Optional[str]:
    """Conservative topic resolution for THIS layer only.

    Deliberately distinct from weakness_service.extract_topic(), which
    returns "General" as a catch-all default for UserWeakArea's legacy
    semantics. That default is not a real topic classification (see
    docs/WEAKNESS_TRACKING_AUDIT.md) and this layer must not inherit it:
    returning None here means "topic unknown", exactly as the milestone
    brief requires, instead of fabricating a bucket.

    The three labels returned here come from services.topic_taxonomy —
    the single authoritative source for the controlled taxonomy (Question
    Engine Phase 4) — rather than being restated as literals in this
    file. Precedence (python, then sql, then "machine learning") and
    behavior are unchanged from before that module existed.
    """
    text = question_text.lower()
    if "python" in text:
        return TOPIC_PYTHON
    if "sql" in text:
        return TOPIC_SQL
    if "machine learning" in text:
        return TOPIC_MACHINE_LEARNING
    return None


class WeaknessClassifier:
    """Pure decision logic. No DB access, no side effects, deterministic
    for identical input (see test_deterministic_classification)."""

    # Hand-picked bands, not a calibrated model — documented in
    # docs/WEAKNESS_TRACKING.md. A value is "strength" territory above
    # this, "weakness" territory below the lower one, "neutral" between.
    _STRENGTH_THRESHOLD = 0.7
    _WEAKNESS_THRESHOLD = 0.3

    def classify(
        self,
        evaluation: EvaluationResult,
        topic: Optional[str],
        question_id: Optional[int] = None,
        evaluation_id: Optional[int] = None,
        session_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> List[WeaknessDecision]:
        decisions: List[WeaknessDecision] = []
        persistence_scope = "persistent" if topic else "session"

        for source, dimension_name in _SOURCE_TO_DIMENSION.items():
            dimension = evaluation.dimensions.get(dimension_name)

            # DEFERRED, missing, or otherwise-not-AVAILABLE dimensions
            # never produce a decision — see module docstring, point 1.
            if dimension is None or dimension.status != AvailabilityStatus.AVAILABLE:
                continue

            evidence_description = self._matching_evidence_description(evaluation, source)

            if dimension.value is None:
                # Marked AVAILABLE but no usable value — an inconclusive,
                # not-fabricated result. Distinct from DEFERRED.
                decisions.append(WeaknessDecision(
                    source=source,
                    classification=SignalClassification.UNKNOWN,
                    reason=(
                        f"{source.value} was marked available but produced no usable value; "
                        f"cannot classify."
                    ),
                    evidence_value=None,
                    evidence_description=evidence_description,
                    confidence=0.0,
                    topic=topic,
                    question_id=question_id,
                    evaluation_id=evaluation_id,
                    session_id=session_id,
                    user_id=user_id,
                    persistence_scope=persistence_scope,
                ))
                continue

            classification, reason = self._classify_value(source, dimension.value)
            confidence = self._confidence_for(dimension.value)

            decisions.append(WeaknessDecision(
                source=source,
                classification=classification,
                reason=reason,
                evidence_value=dimension.value,
                evidence_description=evidence_description,
                confidence=confidence,
                topic=topic,
                question_id=question_id,
                evaluation_id=evaluation_id,
                session_id=session_id,
                user_id=user_id,
                persistence_scope=persistence_scope,
            ))

        return decisions

    def _classify_value(self, source: WeaknessSignalSource, value: float):
        if source == WeaknessSignalSource.STRUCTURE:
            # Binary-ish signal: having one real sentence is a baseline,
            # not evidence of strength — only its absence is meaningful.
            if value <= 0.0:
                return (
                    SignalClassification.WEAKNESS,
                    "Answer lacked a clear explanatory sentence structure.",
                )
            return (
                SignalClassification.NEUTRAL,
                "Answer had at least one real sentence — a baseline, not evidence of strength.",
            )

        if value >= self._STRENGTH_THRESHOLD:
            return (
                SignalClassification.STRENGTH,
                f"{source.value.replace('_', ' ')} was high ({value:.2f}).",
            )
        if value <= self._WEAKNESS_THRESHOLD:
            return (
                SignalClassification.WEAKNESS,
                f"{source.value.replace('_', ' ')} was low ({value:.2f}).",
            )
        return (
            SignalClassification.NEUTRAL,
            f"{source.value.replace('_', ' ')} was moderate ({value:.2f}).",
        )

    def _confidence_for(self, value: float) -> float:
        # Same heuristic spirit as DifficultyPolicy/LegacyEvaluationStrategy:
        # further from the ambiguous midpoint (0.5) -> more confident this
        # classification is right. Not calibrated.
        distance_from_mid = abs(value - 0.5)
        return round(min(0.4 + distance_from_mid, 0.9), 2)

    @staticmethod
    def _matching_evidence_description(evaluation: EvaluationResult, source: WeaknessSignalSource) -> Optional[str]:
        evidence_type = _SOURCE_TO_EVIDENCE_TYPE.get(source)
        for item in evaluation.evidence:
            if item.evidence_type == evidence_type:
                return item.description
        return None
