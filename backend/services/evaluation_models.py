"""
Structured evaluation/evidence domain models.

These types exist so "how good was this answer" is never just a number
again. An EvaluationResult is what an EvaluationStrategy (see
evaluation_strategies.py) produces; it separates the score from the
evidence that justifies it, and is explicit about which evaluation
dimensions the current strategy can actually support versus which ones
are architectural placeholders for a future (e.g. LLM-based) evaluator.

Nothing in this file computes anything — it's pure data shape. See
evaluation_strategies.py for the actual logic, and
docs/EVALUATION_ENGINE.md for the full design rationale.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class AvailabilityStatus(str, Enum):
    """Every dimension score is explicit about its own trustworthiness.

    AVAILABLE — the evaluating strategy computed a real (even if weak or
        proxy) signal for this dimension on THIS answer.
    DEFERRED  — no strategy today computes this dimension at all; it is
        architecturally reserved for a future evaluator (e.g. an LLM
        that can actually assess reasoning quality). The current
        system has no defensible way to estimate it, at all, for any
        answer — not "we chose not to bother," but "we cannot yet."
    UNKNOWN   — this particular evaluation didn't attempt to determine
        this dimension, even though the strategy generally could (for
        example, when no real evaluation was attempted at all — see
        EvaluationResult.evaluated).
    """
    AVAILABLE = "available"
    DEFERRED = "deferred"
    UNKNOWN = "unknown"


class DimensionName(str, Enum):
    TECHNICAL_CORRECTNESS = "technical_correctness"
    RELEVANCE = "relevance"
    CONCEPTUAL_UNDERSTANDING = "conceptual_understanding"
    TECHNICAL_DEPTH = "technical_depth"
    COMPLETENESS = "completeness"
    CONCEPT_COVERAGE = "concept_coverage"
    REASONING = "reasoning"
    EXAMPLES = "examples"
    COMMUNICATION = "communication"
    STRUCTURE = "structure"
    CONSISTENCY = "consistency"


class EvidenceType(str, Enum):
    KEYWORD_MATCH = "keyword_match"
    SEMANTIC_SIMILARITY = "semantic_similarity"
    ANSWER_LENGTH = "answer_length"
    TOPIC_MATCH = "topic_match"
    SENTENCE_STRUCTURE = "sentence_structure"


@dataclass
class DimensionScore:
    name: DimensionName
    status: AvailabilityStatus
    # 0.0-1.0, normalized. Only meaningful when status == AVAILABLE —
    # left None otherwise rather than defaulting to 0, since 0 would
    # falsely read as "assessed as poor" instead of "not assessed."
    value: Optional[float] = None
    # Always populated: explains either how the value was derived, or
    # why this dimension has no value (per its status).
    rationale: str = ""


@dataclass
class EvidenceItem:
    """One concrete signal that fed into the evaluation. This is the
    "why" behind the score — detected keyword, similarity reading,
    length observation, topic check, etc."""
    evidence_type: EvidenceType
    source: str  # the strategy/component that produced this, e.g. "LegacyEvaluationStrategy"
    description: str  # human-readable, e.g. "Matched expected concept: 'join'"
    value: Optional[float] = None
    confidence: Optional[float] = None


@dataclass
class EvaluationResult:
    """The full structured output of evaluating one answer."""

    strategy_name: str

    # Whether a real evaluation was actually attempted for this answer.
    # False only for inputs an EvaluationStrategy declines to score at
    # all (this milestone's strategies always evaluate what they're
    # given — InterviewEngine is the one that decides NOT to call
    # evaluate() at all for gibberish/meaningless answers, so this flag
    # exists for completeness/future strategies, not because
    # LegacyEvaluationStrategy currently sets it False).
    evaluated: bool = True

    # V1 compatibility score — the exact same 0-10 blended score the
    # old evaluate_answer() returned. Kept for API/DifficultyPolicy
    # backward compatibility; it is NOT a substitute for the structured
    # evidence below.
    overall_score: int = 0
    feedback: str = ""  # legacy feedback text, unchanged, for API compatibility

    dimensions: Dict[DimensionName, DimensionScore] = field(default_factory=dict)

    detected_concepts: List[str] = field(default_factory=list)
    partially_detected_concepts: List[str] = field(default_factory=list)
    missing_concepts: List[str] = field(default_factory=list)

    # Truthful, signal-derived observations — never a claim like
    # "demonstrates strong understanding" unless a dimension is
    # AVAILABLE and actually supports it.
    strengths: List[str] = field(default_factory=list)
    improvement_areas: List[str] = field(default_factory=list)

    evidence: List[EvidenceItem] = field(default_factory=list)

    # Overall confidence in THIS evaluation (0.0-1.0) — a heuristic
    # about how much evidence the evaluator had to work with (e.g. how
    # many expected keywords existed), not a calibrated probability
    # that the score is "correct."
    confidence: float = 0.0

    # Optional short reference answer / coaching hint. Only LLM-backed
    # strategies populate it; the legacy strategy leaves it empty.
    model_answer: str = ""

    def dimension_value(self, name: DimensionName) -> Optional[float]:
        """Convenience accessor: the value of a dimension if and only if
        it's AVAILABLE, else None. Used by the DifficultyPolicy
        integration adapter so a future evaluator's richer dimensions
        flow through automatically without that adapter changing."""
        dim = self.dimensions.get(name)
        if dim and dim.status == AvailabilityStatus.AVAILABLE:
            return dim.value
        return None
