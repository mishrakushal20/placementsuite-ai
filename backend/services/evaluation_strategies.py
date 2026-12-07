"""
Evaluation strategies — pluggable implementations behind one interface,
so a future LLMEvaluationStrategy or HybridEvaluationStrategy can be
swapped in without InterviewEngine, DifficultyPolicy, or any API
contract changing. See docs/EVALUATION_ENGINE.md.

    Evaluator (EvaluationStrategy)
        -> EvaluationResult
            -> Evidence
                -> DifficultyPolicy
                    -> InterviewEngine
"""

from abc import ABC, abstractmethod
from typing import Optional

from services.ai_service import get_similarity_score
from services.evaluation_models import (
    AvailabilityStatus,
    DimensionName,
    DimensionScore,
    EvaluationResult,
    EvidenceItem,
    EvidenceType,
)


class EvaluationStrategy(ABC):
    """Anything that can turn an answer into a structured EvaluationResult."""

    name: str

    @abstractmethod
    def evaluate(
        self,
        answer: str,
        expected_keywords: str,
        difficulty: str = "easy",
        question_text: Optional[str] = None,
    ) -> EvaluationResult:
        ...


class LegacyEvaluationStrategy(EvaluationStrategy):
    """
    The original keyword-overlap + semantic-similarity + length-penalty
    evaluator, unchanged in its actual math, refactored to produce a
    structured EvaluationResult instead of a bare (score, feedback)
    tuple.

    IMPORTANT: this class is a faithful port. `overall_score` and
    `feedback` for a given input are byte-for-byte identical to what
    the pre-milestone `evaluate_answer()` returned — verified by the
    "legacy evaluator compatibility" test. Nothing about how this
    strategy decides a score has changed; what's new is that its
    internal signals (which keywords matched, what the similarity
    reading was, whether the answer had real sentence structure) are
    now returned as structured data instead of being computed and
    thrown away.

    This is explicitly a legacy/fallback strategy, not a technical
    evaluator: it cannot tell whether an answer is factually correct,
    only whether it contains expected words and reads as topically
    similar. See docs/EVALUATION_ENGINE.md for exactly which dimensions
    this strategy can and cannot support, and why.
    """

    name = "LegacyEvaluationStrategy"

    # Same topic keyword table as before — a coarse, hand-written
    # keyword classifier, not a real topic model.
    _TOPIC_KEYWORDS = {
        "sql": ["sql", "join", "query", "table", "database"],
        "python": ["python", "function", "class", "list", "tuple"],
        "api": ["api", "request", "response", "endpoint"],
        "network": ["network", "protocol", "ip", "tcp"],
        "database": ["database", "index", "query", "sql"],
    }

    _TECHNICAL_WORDS = [
        "system", "database", "function",
        "algorithm", "process", "query",
        "class", "object", "network",
        "api", "server", "client",
    ]

    _DIFFICULTY_MULTIPLIER = {"easy": 1, "medium": 1.5, "hard": 2}

    def evaluate(
        self,
        answer: str,
        expected_keywords: str,
        difficulty: str = "easy",
        question_text: Optional[str] = None,
    ) -> EvaluationResult:
        # question_text is accepted for interface compatibility (LLM
        # strategies need it); the legacy formula never used it.
        answer_lower = answer.lower()

        if not expected_keywords:
            expected_keywords = ""

        keywords = [k.strip().lower() for k in expected_keywords.split(",") if k.strip()]

        detected_topic = None
        for topic, words in self._TOPIC_KEYWORDS.items():
            if any(word in expected_keywords.lower() for word in words):
                detected_topic = topic
                break

        matched_keywords = []
        partial_matches = []
        missing_keywords = []

        for keyword in keywords:
            if keyword in answer_lower:
                matched_keywords.append(keyword)
            elif any(word in answer_lower for word in keyword.split()):
                partial_matches.append(keyword)
            else:
                missing_keywords.append(keyword)

        # 🎯 KEYWORD SCORE — unchanged formula
        keyword_score = 0
        keyword_score += len(matched_keywords) * 2
        keyword_score += len(partial_matches) * 1

        if len(keywords) > 0:
            keyword_score = (keyword_score / (len(keywords) * 2)) * 10
        else:
            keyword_score = 0

        word_count = len(answer.split())

        sentences = answer.split(".")
        meaningful_sentences = 0
        for sentence in sentences:
            words = sentence.strip().split()
            if len(words) >= 5:
                meaningful_sentences += 1

        technical_match = any(word in answer_lower for word in self._TECHNICAL_WORDS)

        if word_count > 10 and meaningful_sentences == 0:
            keyword_score -= 3
        if word_count > 15 and not technical_match:
            keyword_score -= 2
        if word_count < 5:
            keyword_score -= 2
        elif word_count > 20:
            keyword_score += 1

        keyword_score *= self._DIFFICULTY_MULTIPLIER.get(difficulty, 1)

        similarity = get_similarity_score(answer, expected_keywords)
        ai_score = similarity * 10

        print("AI Similarity:", similarity)

        topic_match = None  # None = not applicable (no detected_topic); True/False once checked
        if similarity > 0.5 and len(matched_keywords) == 0:
            ai_score *= 0.4

        if detected_topic:
            topic_match = any(word in answer_lower for word in self._TOPIC_KEYWORDS[detected_topic])
            if not topic_match:
                ai_score *= 0.3
                keyword_score *= 0.5

        keyword_score = max(keyword_score, 0)

        final_score = (keyword_score * 0.5) + (ai_score * 0.5)
        final_score = int(min(final_score, 10))
        final_score = max(final_score, 0)

        # 🎯 SMART FEEDBACK — unchanged text/formula
        feedback = ""
        if similarity > 0.75:
            feedback += "Excellent answer. You have a strong conceptual understanding. "
        elif similarity > 0.5:
            feedback += "Good answer, but you can improve clarity and depth. "
        else:
            feedback += "Weak answer. You are missing key concepts. "

        if matched_keywords:
            feedback += f"You covered important concepts like: {', '.join(matched_keywords)}. "
        if partial_matches:
            feedback += f"You partially covered: {', '.join(partial_matches)}. "
        if missing_keywords:
            feedback += f"You missed key concepts such as: {', '.join(missing_keywords)}. "
        if similarity < 0.7:
            feedback += "Try to include proper definitions, working principles, and real-world examples. "
        if meaningful_sentences == 0:
            feedback += "Your answer lacks proper explanation structure. "
        if word_count < 5:
            feedback += "Your answer is too short. Try to explain in more detail. "
        elif word_count > 25:
            feedback += "Good detailed answer. Try to keep it structured and to the point. "

        # ------------------------------------------------------------
        # Everything above is the unchanged legacy formula. Everything
        # below turns its intermediate signals into structured
        # evidence/dimensions instead of discarding them.
        # ------------------------------------------------------------

        evidence = []

        evidence.append(EvidenceItem(
            evidence_type=EvidenceType.KEYWORD_MATCH,
            source=self.name,
            description=(
                f"{len(matched_keywords)}/{len(keywords)} expected concepts matched exactly, "
                f"{len(partial_matches)} partially matched, {len(missing_keywords)} missing."
                if keywords else "No expected keywords were configured for this question."
            ),
            value=(len(matched_keywords) / len(keywords)) if keywords else None,
        ))

        evidence.append(EvidenceItem(
            evidence_type=EvidenceType.SEMANTIC_SIMILARITY,
            source=self.name,
            description=(
                f"Semantic similarity between answer and expected-keywords text: {similarity:.2f}."
            ),
            value=similarity,
        ))

        evidence.append(EvidenceItem(
            evidence_type=EvidenceType.ANSWER_LENGTH,
            source=self.name,
            description=(
                f"Answer is {word_count} words across {meaningful_sentences} "
                f"sentence(s) with 5+ words."
            ),
            value=float(word_count),
        ))

        if detected_topic:
            evidence.append(EvidenceItem(
                evidence_type=EvidenceType.TOPIC_MATCH,
                source=self.name,
                description=(
                    f"Question topic detected as '{detected_topic}' from its expected "
                    f"keywords; answer {'did' if topic_match else 'did not'} mention "
                    f"related terms."
                ),
                value=1.0 if topic_match else 0.0,
            ))

        evidence.append(EvidenceItem(
            evidence_type=EvidenceType.SENTENCE_STRUCTURE,
            source=self.name,
            description=(
                f"{meaningful_sentences} sentence(s) with at least 5 words detected."
            ),
            value=1.0 if meaningful_sentences > 0 else 0.0,
        ))

        # ------------------------------------------------------------
        # Dimensions — honest about what this strategy can and cannot
        # support. See docs/EVALUATION_ENGINE.md for the full mapping
        # and reasoning.
        # ------------------------------------------------------------
        concept_coverage_value = (len(matched_keywords) / len(keywords)) if keywords else None
        dimensions = {
            DimensionName.CONCEPT_COVERAGE: DimensionScore(
                name=DimensionName.CONCEPT_COVERAGE,
                status=AvailabilityStatus.AVAILABLE if keywords else AvailabilityStatus.UNKNOWN,
                value=concept_coverage_value,
                rationale=(
                    "Proportion of expected keywords found in the answer."
                    if keywords else
                    "No expected keywords were configured for this question, so "
                    "coverage cannot be measured."
                ),
            ),
            DimensionName.RELEVANCE: DimensionScore(
                name=DimensionName.RELEVANCE,
                status=AvailabilityStatus.AVAILABLE,
                value=similarity,
                rationale=(
                    "Semantic similarity between the answer and the expected-keywords "
                    "text. This measures topical closeness, not correctness."
                ),
            ),
            DimensionName.STRUCTURE: DimensionScore(
                name=DimensionName.STRUCTURE,
                status=AvailabilityStatus.AVAILABLE,
                value=1.0 if meaningful_sentences > 0 else 0.0,
                rationale=(
                    "Whether the answer contains at least one sentence with 5+ words. "
                    "This is a crude proxy for 'wrote something substantive', not a "
                    "grammar or clarity assessment."
                ),
            ),
            # Everything below is honestly DEFERRED: the legacy
            # evaluator has no defensible signal for these at all.
            DimensionName.TECHNICAL_CORRECTNESS: DimensionScore(
                name=DimensionName.TECHNICAL_CORRECTNESS,
                status=AvailabilityStatus.DEFERRED,
                rationale=(
                    "Keyword presence does not establish correctness — an answer can "
                    "mention the right words while being technically wrong. This "
                    "requires a future evaluator that actually checks claims."
                ),
            ),
            DimensionName.CONCEPTUAL_UNDERSTANDING: DimensionScore(
                name=DimensionName.CONCEPTUAL_UNDERSTANDING,
                status=AvailabilityStatus.DEFERRED,
                rationale=(
                    "The legacy feedback text says 'strong conceptual understanding' "
                    "when similarity is high, but similarity to a keyword list is not "
                    "evidence of understanding — a well-memorized buzzword answer would "
                    "score the same as a genuinely understood one. Deliberately not "
                    "claimed here even though the legacy feedback string (kept "
                    "unchanged for API compatibility) still says it."
                ),
            ),
            DimensionName.TECHNICAL_DEPTH: DimensionScore(
                name=DimensionName.TECHNICAL_DEPTH,
                status=AvailabilityStatus.DEFERRED,
                rationale=(
                    "Word count is not depth — a long answer can be padding, and a "
                    "short one can be precise. No real depth signal exists today."
                ),
            ),
            DimensionName.COMPLETENESS: DimensionScore(
                name=DimensionName.COMPLETENESS,
                status=AvailabilityStatus.DEFERRED,
                rationale=(
                    "Distinct from concept coverage: completeness would mean the "
                    "answer's argument/explanation is whole, not just that keywords "
                    "appear. Not measured today."
                ),
            ),
            DimensionName.REASONING: DimensionScore(
                name=DimensionName.REASONING,
                status=AvailabilityStatus.DEFERRED,
                rationale="No reasoning-chain detection exists in the current evaluator.",
            ),
            DimensionName.EXAMPLES: DimensionScore(
                name=DimensionName.EXAMPLES,
                status=AvailabilityStatus.DEFERRED,
                rationale=(
                    "The legacy feedback prompts the candidate to include examples, "
                    "but nothing detects whether they actually did."
                ),
            ),
            DimensionName.COMMUNICATION: DimensionScore(
                name=DimensionName.COMMUNICATION,
                status=AvailabilityStatus.DEFERRED,
                rationale=(
                    "No clarity/grammar/filler-word analysis exists — sentence "
                    "structure (above) is a weak, distinct proxy, not communication "
                    "quality."
                ),
            ),
            DimensionName.CONSISTENCY: DimensionScore(
                name=DimensionName.CONSISTENCY,
                status=AvailabilityStatus.DEFERRED,
                rationale=(
                    "Consistency requires comparing this answer against the "
                    "candidate's other answers/history, which this per-answer "
                    "strategy does not have access to."
                ),
            ),
        }

        # ------------------------------------------------------------
        # Strengths / improvement areas — derived directly from the
        # same computed signals above, never a free-standing claim.
        # ------------------------------------------------------------
        strengths = []
        improvement_areas = []

        if matched_keywords:
            strengths.append(f"Mentioned expected concept(s): {', '.join(matched_keywords)}.")
        if meaningful_sentences > 0:
            strengths.append("Answer included at least one well-formed explanatory sentence.")

        if missing_keywords:
            improvement_areas.append(f"Missing expected concept(s): {', '.join(missing_keywords)}.")
        if meaningful_sentences == 0:
            improvement_areas.append("Answer lacks a clear explanatory sentence structure.")
        if word_count < 5:
            improvement_areas.append("Answer is very short — more detail would help.")
        if detected_topic and topic_match is False:
            improvement_areas.append(
                f"Answer doesn't appear to engage with the question's topic ('{detected_topic}')."
            )

        # Confidence: a heuristic based on how much to work with existed
        # (more expected keywords -> a more informative match ratio),
        # capped and documented as a heuristic, not a calibrated
        # probability. Deliberately simple, matching the spirit of
        # DifficultyPolicy's confidence heuristic.
        confidence = 0.3 if not keywords else min(0.3 + 0.1 * len(keywords), 0.8)
        confidence = round(confidence, 2)

        return EvaluationResult(
            strategy_name=self.name,
            evaluated=True,
            overall_score=final_score,
            feedback=feedback,
            dimensions=dimensions,
            detected_concepts=matched_keywords,
            partially_detected_concepts=partial_matches,
            missing_concepts=missing_keywords,
            strengths=strengths,
            improvement_areas=improvement_areas,
            evidence=evidence,
            confidence=confidence,
        )
