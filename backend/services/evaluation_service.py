"""
Evaluation entry point.

This module is intentionally thin: it owns strategy selection, nothing
else. The actual evaluation logic lives in evaluation_strategies.py
(pluggable EvaluationStrategy implementations), and the structured
result shape lives in evaluation_models.py.

Two public functions:

  evaluate(...)         -> EvaluationResult   (new — structured, use this)
  evaluate_answer(...)  -> (score, feedback)  (legacy — unchanged signature
                                                and behavior, kept so any
                                                existing caller doesn't break)

InterviewEngine calls evaluate(). Nothing in this milestone changes
InterviewEngine's ownership of interview transitions — this module only
ever proposes an evaluation; it never touches interview state.
"""

from typing import Optional

from services.evaluation_models import EvaluationResult
from services.evaluation_strategies import EvaluationStrategy, LegacyEvaluationStrategy
from services.gemini_client import is_configured as _gemini_configured
from services.gemini_evaluation import HybridEvaluationStrategy


# The default/only strategy today. A future LLMEvaluationStrategy or
# HybridEvaluationStrategy can be passed explicitly to evaluate(), or
# swapped in here, without any caller needing to change — that's the
# point of the EvaluationStrategy abstraction.
# With GEMINI_API_KEY set, grading is done by Gemini and silently falls back
# to the legacy evaluator if the API is unavailable. Without a key (local
# dev, the test suite) the legacy evaluator is used directly.
_default_strategy: EvaluationStrategy = (
    HybridEvaluationStrategy() if _gemini_configured() else LegacyEvaluationStrategy()
)


def evaluate(
    answer: str,
    expected_keywords: str,
    difficulty: str = "easy",
    strategy: Optional[EvaluationStrategy] = None,
    question_text: Optional[str] = None,
) -> EvaluationResult:
    strategy = strategy or _default_strategy
    return strategy.evaluate(answer, expected_keywords, difficulty, question_text)


def evaluate_answer(answer: str, expected_keywords: str, difficulty: str = "easy"):
    """Legacy compatibility wrapper. Same signature and same
    (score, feedback) return shape as before this milestone — verified
    byte-for-byte by the legacy-compatibility tests. New code should
    call evaluate() for the structured result instead."""
    result = evaluate(answer, expected_keywords, difficulty)
    return result.overall_score, result.feedback
