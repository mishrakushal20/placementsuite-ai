# Evaluation/Evidence Engine — Phase 1 Structured Slice

`backend/services/evaluation_models.py`, `evaluation_strategies.py`, `evaluation_service.py`

**This is an evaluation architecture milestone, not the final AI evaluator.** Nothing about how well an answer is actually judged has changed — the exact same keyword/similarity/length formula from before this milestone still produces the exact same score and feedback text (verified byte-for-byte; see "Legacy evaluator" below). What's new is that the formula's internal signals are now structured, honestly labeled, and persisted, instead of being computed and thrown away. A future evaluator plugs into the same seams this milestone establishes.

## Architecture

```
Answer
  → ValidationService        (gibberish/meaningless? — InterviewEngine's call, unchanged)
  → EvaluationStrategy        (evaluate_answer() → EvaluationResult)
      → dimensions             (per-dimension AVAILABLE/DEFERRED/UNKNOWN)
      → evidence                (concrete signals: keyword match, similarity, length, topic, structure)
      → detected/missing concepts, strengths, improvement areas
      → overall_score, feedback (V1 compatibility — unchanged legacy values)
  → InterviewEngine persists the evaluation + evidence, then:
      → builds PerformanceSignals from it (some fields populated, most still None)
      → DifficultyPolicy.decide(signals)
  → InterviewEngine performs the transition
```

`InterviewEngine` remains the only owner of interview state transitions — this milestone does not move any transition logic into `EvaluationService`. Evaluation is a proposal; the engine decides what it means.

## Evaluation contract

```python
@dataclass
class EvaluationResult:
    strategy_name: str
    evaluated: bool
    overall_score: int          # V1 compatibility score, unchanged formula
    feedback: str                # legacy feedback text, unchanged
    dimensions: Dict[DimensionName, DimensionScore]
    detected_concepts: List[str]
    partially_detected_concepts: List[str]
    missing_concepts: List[str]
    strengths: List[str]
    improvement_areas: List[str]
    evidence: List[EvidenceItem]
    confidence: float

@dataclass
class DimensionScore:
    name: DimensionName
    status: AvailabilityStatus   # AVAILABLE | DEFERRED | UNKNOWN
    value: Optional[float]       # only meaningful when AVAILABLE
    rationale: str                # always populated — explains the value OR the absence of one

@dataclass
class EvidenceItem:
    evidence_type: EvidenceType   # keyword_match | semantic_similarity | answer_length | topic_match | sentence_structure
    source: str                    # e.g. "LegacyEvaluationStrategy"
    description: str
    value: Optional[float]
    confidence: Optional[float]
```

`AvailabilityStatus` has three states, deliberately distinct:

- **AVAILABLE** — the strategy computed a real (even if weak/proxy) signal for this dimension, on this answer.
- **DEFERRED** — no strategy today computes this dimension at all, for any answer. Not "we chose not to," but "we cannot yet" — reserved for a future evaluator.
- **UNKNOWN** — this particular evaluation didn't attempt this dimension even though the strategy generally could (for example, concept coverage when a question has no expected keywords configured at all).

## Evidence model

Evidence answers "why", not just "what". Every `EvaluationResult` carries a list of `EvidenceItem`s — the concrete signals that fed into the score: how many expected keywords matched exactly vs. partially vs. not at all, the semantic similarity reading, the word/sentence-count observation, and (when the question's keywords imply a topic) whether the answer engaged with it. These are exactly the legacy evaluator's actual internal computations, surfaced instead of discarded.

**Evidence is truthful by construction.** Strengths and improvement areas are derived directly from the same computed signals (matched keywords → strength; missing keywords / no real sentence / off-topic → improvement area) — never a free-standing claim like "candidate demonstrated strong understanding." Notably, the *legacy feedback string* (kept byte-for-byte unchanged for API compatibility) still says "you have a strong conceptual understanding" when similarity is high — but the structured `CONCEPTUAL_UNDERSTANDING` dimension is explicitly `DEFERRED`, with a rationale explaining that similarity-to-keywords is not evidence of understanding. This is a deliberate, documented discrepancy between the old prose (preserved for compatibility) and the new honest structured evidence, not an oversight.

## Persistence

Two new tables (see `db/migrations/0003_evaluation_evidence.sql`):

- **`answer_evaluations`** — one row per real evaluation performed (`user_id`, `session_id`, `question_id`, `strategy_name`, `overall_score`, `confidence`, `created_at`). Never created for gibberish/meaningless answers, since `InterviewEngine` never calls the evaluator for those.
- **`evaluation_evidence_items`** — one row per evidence item, FK'd to its evaluation, with `evidence_type`, `source`, `content`, `value`, `confidence`. `user_id`/`session_id`/`question_id` are denormalized onto this table too (matching the existing `UserWeakArea` pattern in this codebase), so ownership/isolation queries don't need a join.

This is deliberately two tables, not a JSON blob and not a dozen normalized tables — the simplest schema that supports "which evaluation, which evidence, whose, on what question."

## Signals currently available

The legacy strategy honestly supports three real dimensions:

| Dimension | Status | Basis |
|---|---|---|
| `CONCEPT_COVERAGE` | AVAILABLE (UNKNOWN if no keywords configured) | Proportion of expected keywords found in the answer |
| `RELEVANCE` | AVAILABLE | Semantic similarity to the expected-keywords text |
| `STRUCTURE` | AVAILABLE | Whether the answer has at least one sentence with 5+ words |

Everything else — `TECHNICAL_CORRECTNESS`, `CONCEPTUAL_UNDERSTANDING`, `TECHNICAL_DEPTH`, `COMPLETENESS`, `REASONING`, `EXAMPLES`, `COMMUNICATION`, `CONSISTENCY` — is `DEFERRED`, with a rationale explaining specifically why the current evaluator has no defensible signal for it (see `evaluation_strategies.py` for the exact reasoning per dimension).

## Signals deferred to a future (LLM) evaluator

The dimensions above marked `DEFERRED` are exactly the boundary a future `LLMEvaluationStrategy` would need to cross: actual correctness checking, genuine understanding assessment (not just keyword/embedding proximity), real depth/completeness judgment, reasoning-chain detection, example detection, and communication-quality analysis. `EvaluationResult`'s shape doesn't need to change to support this — a new strategy just needs to mark more dimensions `AVAILABLE` with real values.

## Legacy evaluator

`LegacyEvaluationStrategy` (`evaluation_strategies.py`) is the pre-milestone keyword-overlap + semantic-similarity + length-penalty formula, ported without changing its math. Verified byte-for-byte identical against the original implementation across 9 diverse test cases (see the milestone report). It is explicitly documented as a fallback strategy, not a technical evaluator — it cannot tell whether an answer is factually correct, only whether it contains expected words and reads as topically similar.

`evaluate_answer(answer, expected_keywords, difficulty) -> (score, feedback)` still exists with its exact original signature and behavior, as a thin wrapper around the new `evaluate(...) -> EvaluationResult`, in case any external caller still depends on the tuple shape.

## Strategy-based architecture

```python
class EvaluationStrategy(ABC):
    def evaluate(self, answer, expected_keywords, difficulty) -> EvaluationResult: ...

class LegacyEvaluationStrategy(EvaluationStrategy): ...
# Future: LLMEvaluationStrategy(EvaluationStrategy), HybridEvaluationStrategy(EvaluationStrategy)
```

`evaluate(answer, expected_keywords, difficulty, strategy=None)` in `evaluation_service.py` defaults to `LegacyEvaluationStrategy` but accepts any `EvaluationStrategy`. Swapping in a future evaluator requires no change to `InterviewEngine`, `DifficultyPolicy`, the API response shape, or database transition logic — only the strategy passed to `evaluate()`.

## DifficultyPolicy integration

`InterviewEngine._collect_difficulty_signals` now accepts the `EvaluationResult` and calls `evaluation.dimension_value(DimensionName.X)` for each of `PerformanceSignals`' deferred fields (`conceptual_understanding`, `technical_depth`, `completeness`, `communication`, `consistency`). `dimension_value()` returns a real value only when that dimension's status is `AVAILABLE` — today, `LegacyEvaluationStrategy` marks all five `DEFERRED`, so this always yields `None` and `DifficultyPolicy`'s V1 behavior is completely unchanged. The day a future evaluator marks any of these `AVAILABLE`, the value flows into `PerformanceSignals` automatically, with no change needed in `InterviewEngine` or `DifficultyPolicy`'s data plumbing — a V2 policy would still need to be written to actually *use* the new signal, but the pipe already exists.

`DifficultyPolicy` itself was **not modified** in this milestone, exactly as instructed.

## API compatibility

`/interview/answer` continues to return `score`, `feedback`, `completed`, and (depending on transition) `next_question`/`follow_up`/`message` exactly as before. A new, purely additive `evaluation` object is included whenever a real evaluation occurred (omitted for `RETRY` transitions, since no evaluation happened):

```json
{
  "score": 9,
  "feedback": "Excellent answer. ...",
  "completed": false,
  "next_question": "...",
  "next_question_id": 42,
  "evaluation": {
    "strategy": "LegacyEvaluationStrategy",
    "confidence": 0.7,
    "detected_concepts": ["python", "function"],
    "partially_detected_concepts": [],
    "missing_concepts": [],
    "strengths": ["Mentioned expected concept(s): python, function."],
    "improvement_areas": [],
    "dimensions": {
      "concept_coverage": {"status": "available", "value": 1.0, "rationale": "..."},
      "technical_correctness": {"status": "deferred", "value": null, "rationale": "..."}
    }
  }
}
```

No existing frontend consumer needs to change; the existing frontend prototype in this repo doesn't read the new field at all yet.

## Known limitations

- Only 3 of 11 dimensions are genuinely computed; the rest are honestly `DEFERRED`, not estimated.
- `RELEVANCE` measures topical similarity, not correctness — a confidently wrong but topically-similar answer scores the same as a correct one on this dimension.
- `CONCEPT_COVERAGE` is exact/partial keyword string matching, not semantic concept detection.
- `STRUCTURE` is a crude "has a real sentence" proxy, not a grammar or clarity assessment.
- The legacy feedback text (kept for compatibility) still makes a "strong conceptual understanding" claim the structured dimensions deliberately do not — this is a known, documented discrepancy, not a bug.
- `confidence` (both per-evidence-item and overall) is a heuristic based on how many expected keywords existed, not a calibrated probability.
- `DifficultyPolicy` does not yet use any of the newly-plumbed dimension fields — the pipe exists, nothing flows through it meaningfully yet (all `DEFERRED` dimensions yield `None`).
- Evidence persistence adds 2 extra DB writes per real evaluation (one `AnswerEvaluation` + a few `EvaluationEvidenceItem` rows) — not a performance concern at this scale, but worth knowing if this ever needs to be a hot path.
