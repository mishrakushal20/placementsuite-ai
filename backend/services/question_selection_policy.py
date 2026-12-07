"""
QuestionSelectionPolicy — deterministically selects among EXISTING
QuestionBank candidates. It does not generate questions, does not touch
the database, does not mutate InterviewSession/InterviewQuestion state,
and does not decide anything about interview flow beyond "which of
these candidates, if any, is the pick."

    DifficultyPolicy.decide() → target_difficulty
                                     │
                                     ▼
    InterviewEngine gathers eligible QuestionBank candidates,
    builds a QuestionSelectionContext
                                     │
                                     ▼
    QuestionSelectionPolicy.select(context, candidates)
                                     │
                                     ▼
    QuestionSelectionDecision (selected_question_id or None)
                                     │
                                     ▼
    InterviewEngine creates the InterviewQuestion row and performs
    the transition

This is explicitly NOT a fully adaptive question engine yet — no LLM
generation, no resume/project/GitHub awareness, no active weak-topic
biasing. See docs/QUESTION_ENGINE.md for exactly what V1 does and does
not do, and why.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class SelectionStrategy(str, Enum):
    # A preferred topic was given and at least one candidate matched it.
    TOPIC_MATCHED = "topic_matched"
    # No preferred topic was given, or one was given but nothing matched
    # it — selection fell back to difficulty/role eligibility alone.
    DIFFICULTY_ONLY = "difficulty_only"
    # No eligible candidates at all, under any fallback.
    EXHAUSTED = "exhausted"


@dataclass
class QuestionCandidate:
    """A read-only view of one QuestionBank row. Deliberately not the
    ORM object itself — the policy never touches the database and
    cannot accidentally mutate a live row."""
    id: int
    question_text: str
    expected_keywords: Optional[str]
    difficulty: str
    # As of Question Engine Phase 3, this comes directly from the
    # structured QuestionBank.topic column (the authoritative source —
    # see InterviewEngine._eligible_question_candidates). Before Phase
    # 3 it was re-derived from question text via
    # weakness_classifier.resolve_conservative_topic(); that is no
    # longer how QuestionBank candidates get a topic. Either way, this
    # field is just an opaque, already-resolved string to this
    # policy — None when the topic is unknown/ambiguous, never a
    # fabricated "General" bucket, and this class has no opinion about
    # where the string came from.
    topic: Optional[str] = None


@dataclass
class QuestionSelectionContext:
    session_id: int
    role: str
    stage: str  # session.current_stage — informational today; see docs/QUESTION_ENGINE.md
    current_difficulty: str

    asked_question_texts: List[str] = field(default_factory=list)

    # The just-answered question's conservatively-resolved topic, if
    # any — carried for evidence/traceability. NOT used to filter
    # candidates in V1 (see docs/QUESTION_ENGINE.md, "What V1 does not do").
    topic_hint: Optional[str] = None

    # Topics with SUFFICIENT weakness evidence (see
    # InterviewEngine._sufficiently_weak_topics — a minimal, documented
    # aggregation: a topic only qualifies after multiple independent
    # weakness classifications, never a single answer). Carried for
    # evidence/traceability. NOT used to filter or bias candidates in V1
    # — see docs/QUESTION_ENGINE.md for why this is deliberately inert
    # today.
    weak_topics: List[str] = field(default_factory=list)

    # A specific topic to prefer, when the caller explicitly wants one.
    # Nothing in InterviewEngine sets this today (see docs/QUESTION_ENGINE.md)
    # — it exists so the policy already supports topic-directed selection
    # once a future milestone decides to actually drive it (e.g. from
    # weak_topics), without another interface change.
    preferred_topic: Optional[str] = None


@dataclass
class QuestionSelectionDecision:
    selected_question_id: Optional[int]
    strategy: SelectionStrategy
    reason: str
    evidence: List[str]
    # Heuristic, explicitly labeled — None when no meaningful confidence
    # applies (e.g. EXHAUSTED, or only one eligible candidate exists).
    confidence: Optional[float] = None
    confidence_basis: Optional[str] = None
    fallback_reason: Optional[str] = None


class QuestionSelectionPolicy:
    """Pure decision logic. No DB access, no side effects, deterministic
    for identical input (see test_deterministic_selection)."""

    def select(
        self,
        context: QuestionSelectionContext,
        candidates: List[QuestionCandidate],
    ) -> QuestionSelectionDecision:
        evidence: List[str] = [
            f"{len(candidates)} candidate(s) supplied for role='{context.role}', "
            f"difficulty='{context.current_difficulty}'.",
        ]

        # 1. Exclude already-asked questions (by text, matching the
        # exclusion mechanism InterviewEngine already uses elsewhere).
        eligible = [c for c in candidates if c.question_text not in context.asked_question_texts]
        evidence.append(
            f"{len(eligible)}/{len(candidates)} remain after excluding already-asked questions."
        )

        if not eligible:
            return QuestionSelectionDecision(
                selected_question_id=None,
                strategy=SelectionStrategy.EXHAUSTED,
                reason="No eligible candidates remain after excluding already-asked questions.",
                evidence=evidence,
                fallback_reason="pool_exhausted",
            )

        # 2. If a specific topic is preferred AND it's reliably known
        # (not None — never treat "unknown" as a topic to match against),
        # try to narrow to candidates whose own resolved topic matches.
        if context.preferred_topic:
            topic_matches = [c for c in eligible if c.topic == context.preferred_topic]
            evidence.append(
                f"{len(topic_matches)}/{len(eligible)} eligible candidate(s) match "
                f"preferred topic '{context.preferred_topic}'."
            )
            if topic_matches:
                selected = self._deterministic_pick(topic_matches)
                evidence.append(f"Deterministic tie-break selected candidate id={selected.id} (lowest id).")
                return QuestionSelectionDecision(
                    selected_question_id=selected.id,
                    strategy=SelectionStrategy.TOPIC_MATCHED,
                    reason=(
                        f"Selected a candidate matching preferred topic "
                        f"'{context.preferred_topic}' at difficulty '{context.current_difficulty}'."
                    ),
                    evidence=evidence,
                    confidence=0.6,
                    confidence_basis="heuristic",
                )
            # Preferred topic requested but nothing matched — fall
            # through to difficulty-only selection rather than failing.
            evidence.append(
                "No candidates matched the preferred topic; falling back to difficulty-only selection."
            )

        # 3. Difficulty-only selection (the default path when no topic
        # is preferred, or the preferred topic had no matches).
        selected = self._deterministic_pick(eligible)
        evidence.append(f"Deterministic tie-break selected candidate id={selected.id} (lowest id).")

        if context.weak_topics:
            # Surfaced for traceability only — see module docstring and
            # docs/QUESTION_ENGINE.md for why this does not affect the
            # decision in V1.
            evidence.append(
                f"Topics with sufficient weakness evidence for this candidate: "
                f"{context.weak_topics} (not used to bias selection in this version)."
            )

        return QuestionSelectionDecision(
            selected_question_id=selected.id,
            strategy=SelectionStrategy.DIFFICULTY_ONLY,
            reason=(
                f"Selected a candidate at difficulty '{context.current_difficulty}' "
                f"with no topic preference applied."
            ),
            evidence=evidence,
            confidence=0.5,
            confidence_basis="heuristic",
        )

    @staticmethod
    def _deterministic_pick(candidates: List[QuestionCandidate]) -> QuestionCandidate:
        """Stable, deterministic tie-break: lowest QuestionBank id.
        Not random, not weighted — the same candidate set always
        produces the same pick, which is the whole point of this
        milestone (see test_deterministic_selection)."""
        return min(candidates, key=lambda c: c.id)
