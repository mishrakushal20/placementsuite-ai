# Evaluation/Evidence Engine — Phase 1 Structured Slice — Milestone Report

Committed on top of the accepted DifficultyPolicy milestone (`7e652ab`), itself on top of InterviewEngine (`cd0b482`) and Phase 0/1 (`00b41ed`). Nothing prior was modified except `InterviewEngine`'s evaluation call site and `interview_routes.py`'s response serialization — both expected, scoped changes.

---

## 1. Files changed

| File | Type |
|---|---|
| `backend/services/evaluation_models.py` | **New** — domain contracts (`EvaluationResult`, `DimensionScore`, `EvidenceItem`, enums) |
| `backend/services/evaluation_strategies.py` | **New** — `EvaluationStrategy` ABC + `LegacyEvaluationStrategy` |
| `backend/tests/test_evaluation_engine.py` | **New** — 16 unit tests |
| `backend/db/migrations/0003_evaluation_evidence.sql` | **New** — two-table migration |
| `docs/EVALUATION_ENGINE.md` | **New** — dedicated design/reference doc |
| `docs/PHASE4_EVALUATION_EVIDENCE_REPORT.md` | **New** — this report |
| `backend/services/evaluation_service.py` | Rewritten — thin strategy-selecting entry point; `evaluate_answer()` kept as a verified-identical legacy wrapper |
| `backend/db/models.py` | Modified — added `AnswerEvaluation`, `EvaluationEvidenceItem` |
| `backend/services/interview_engine.py` | Modified — calls `evaluate()` instead of `evaluate_answer()`, persists evaluation+evidence, threads `evaluation` through transition methods, maps dimensions into `PerformanceSignals` |
| `backend/routes/interview_routes.py` | Modified — additive `evaluation` key in the API response |
| `backend/tests/test_interview_engine.py` | Modified — 2 new tests appended (persistence, cross-user isolation) |
| `docs/ARCHITECTURE.md` | Updated — evaluation/evidence flow added |

---

## 2. Evaluation architecture

```
Answer
  → ValidationService (unchanged, InterviewEngine's call)
  → EvaluationStrategy.evaluate()  [pluggable: LegacyEvaluationStrategy today]
      → EvaluationResult (dimensions + evidence + V1 score/feedback)
  → InterviewEngine persists (AnswerEvaluation + EvaluationEvidenceItem)
  → InterviewEngine._collect_difficulty_signals() maps AVAILABLE dimensions → PerformanceSignals
  → DifficultyPolicy.decide()  [unmodified this milestone]
  → InterviewEngine performs the transition, attaches `evaluation` to the result
  → routes/interview_routes.py adds it to the API response (additive)
```

`InterviewEngine` remains the sole owner of transitions — nothing was moved into `EvaluationService`. Full diagram in `docs/ARCHITECTURE.md`.

---

## 3. Evaluation contract

```python
@dataclass
class EvaluationResult:
    strategy_name: str
    evaluated: bool
    overall_score: int            # V1 compatibility score — unchanged formula
    feedback: str                  # legacy feedback text — unchanged
    dimensions: Dict[DimensionName, DimensionScore]
    detected_concepts, partially_detected_concepts, missing_concepts: List[str]
    strengths, improvement_areas: List[str]
    evidence: List[EvidenceItem]
    confidence: float
```

`DimensionScore.status` is one of `AVAILABLE` / `DEFERRED` / `UNKNOWN`, precisely distinguished (see `docs/EVALUATION_ENGINE.md`: DEFERRED = "no strategy can do this yet, for any answer"; UNKNOWN = "this dimension wasn't attempted in this particular case"). Plain dataclasses, consistent with `DifficultyDecision`'s existing style, for the same reason: no request/response boundary to validate against internally.

---

## 4. Evidence model

`EvidenceItem` (evidence_type, source, description, value, confidence) — one per concrete signal (keyword match ratio, semantic similarity reading, answer length/sentence count, topic-match check). Persisted via two new tables: `answer_evaluations` (one row per real evaluation) and `evaluation_evidence_items` (one row per evidence item, FK'd to its evaluation). `user_id`/`session_id`/`question_id` denormalized onto both, matching this codebase's existing `UserWeakArea` pattern, specifically so ownership-isolation queries need no join.

Strengths/improvement areas are derived directly from the same computed signals — never a free-standing claim. Notably, the legacy feedback text (kept unchanged for compatibility) still says "strong conceptual understanding" for high-similarity answers; the structured `CONCEPTUAL_UNDERSTANDING` dimension deliberately marks this `DEFERRED` with a rationale explaining why similarity isn't evidence of understanding. This is a documented, intentional discrepancy between old prose and new honest structure, not an oversight.

---

## 5. Signals currently available

Three real dimensions, honestly scoped:

- **`CONCEPT_COVERAGE`** (AVAILABLE, or UNKNOWN if no keywords configured) — proportion of expected keywords found.
- **`RELEVANCE`** (AVAILABLE) — semantic similarity to the expected-keywords text.
- **`STRUCTURE`** (AVAILABLE) — whether the answer has at least one real (5+ word) sentence.

---

## 6. Signals deferred

`TECHNICAL_CORRECTNESS`, `CONCEPTUAL_UNDERSTANDING`, `TECHNICAL_DEPTH`, `COMPLETENESS`, `REASONING`, `EXAMPLES`, `COMMUNICATION`, `CONSISTENCY` — all `DEFERRED`, each with a specific, honest rationale in `evaluation_strategies.py` explaining exactly why the current evaluator has no defensible signal (e.g., "keyword presence does not establish correctness"; "consistency requires cross-answer history this per-answer strategy doesn't have"). These are the exact boundary a future LLM-based evaluator needs to cross.

---

## 7. Legacy evaluator behavior

`LegacyEvaluationStrategy` is a faithful port — same keyword overlap, semantic similarity, length penalties, topic mismatch handling, difficulty multiplier. **Verified byte-for-byte identical** against the actual original implementation (loaded directly from the pre-milestone baseline commit) across 9 diverse test cases spanning strong/weak/gibberish/short/long/empty inputs and all three difficulty levels — every score and every character of feedback text matched exactly. `evaluate_answer()` still exists with its original signature as a thin wrapper, confirmed identical to the structured result's score/feedback in a dedicated parametrized test.

---

## 8. DifficultyPolicy integration

`InterviewEngine._collect_difficulty_signals` now accepts the `EvaluationResult` and calls `evaluation.dimension_value(DimensionName.X)` for each of `PerformanceSignals`' five deferred fields. Since `LegacyEvaluationStrategy` marks all five `DEFERRED`, `dimension_value()` always returns `None` today — **`DifficultyPolicy`'s V1 behavior is completely unchanged**, and `difficulty_policy.py` itself was not modified, exactly as instructed. The pipe exists; nothing flows through it meaningfully yet. A future evaluator marking any of these `AVAILABLE` would populate them automatically, with no further plumbing changes needed (a V2 policy would still need to be written to actually use the new signal).

---

## 9. Database changes

Two new tables (`db/migrations/0003_evaluation_evidence.sql`): `answer_evaluations` and `evaluation_evidence_items`. No existing table modified. As with prior migrations, a fresh database gets these automatically via `create_all()`; an existing Postgres database needs the migration run manually, **after a backup** — I still don't have access to your real database to do that myself.

I considered and rejected two alternatives: dumping the whole `EvaluationResult` into one JSON blob column (loses the ability to query/filter individual evidence items or aggregate confidence across evaluations — exactly what "avoid unstructured blobs" was warning against), and a fully normalized per-dimension table (unnecessary granularity for what's actually queried today — evidence items already carry `evidence_type` as a column, which is enough to filter by kind without a separate dimensions table).

---

## 10. Tests added

`backend/tests/test_evaluation_engine.py` — 16 tests (pure strategy tests, no DB):
1. `test_strong_answer_yields_high_score_and_matched_concepts`
2. `test_weak_answer_yields_low_score_and_missing_concepts`
3. `test_short_valid_answer_is_still_evaluated`
4. `test_gibberish_answer_still_produces_a_structured_result`
5. `test_keyword_match_evidence_is_recorded`
6. `test_semantic_similarity_evidence_and_relevance_dimension_are_recorded`
7. `test_topic_mismatch_is_recorded_as_evidence_and_improvement_area`
8. `test_missing_concepts_are_listed_and_explained`
9. `test_structured_output_shape`
10. `test_confidence_is_present_and_bounded`
11. `test_evaluate_answer_legacy_wrapper_matches_structured_result` (parametrized × 5)
12. `test_repeated_evaluation_is_deterministic`

Plus 2 appended to `test_interview_engine.py` (persistence needs a DB, so these live where the other DB-backed engine tests do):
13. `test_evaluation_and_evidence_are_persisted_against_correct_question`
14. `test_evaluation_evidence_cross_user_isolation`

That's all 14 of your specified scenarios, with #11 (legacy compatibility) parametrized across 5 cases rather than one.

---

## 11. Total test results

```
tests/test_difficulty_policy.py   .................. (18 passed)
tests/test_evaluation_engine.py   ................    (16 passed)
tests/test_interview_engine.py    ..............       (14 passed)
tests/test_phase1_scenarios.py    ..........            (10 passed)
==================== 58 passed in ~7.7s ====================
```

Run 3 times consecutively with no flakiness. Also independently verified: (a) byte-for-byte legacy-formula equivalence against the actual pre-milestone source (not just the new wrapper — the underlying math itself), and (b) a live end-to-end HTTP request showing the exact new response shape with the additive `evaluation` field alongside the unchanged `score`/`feedback`/`completed` keys.

---

## 12. Remaining limitations

All stated plainly in `docs/EVALUATION_ENGINE.md`:

- Only 3 of 11 dimensions are genuinely computed; the other 8 are honestly `DEFERRED`.
- `RELEVANCE` is topical similarity, not correctness — a confident wrong answer scores the same as a correct one on this dimension.
- `CONCEPT_COVERAGE` is string matching, not semantic concept detection.
- `STRUCTURE` is a crude "wrote a real sentence" proxy, not clarity/grammar.
- The legacy feedback string's "strong conceptual understanding" phrasing is preserved for compatibility but contradicts the structured `CONCEPTUAL_UNDERSTANDING: DEFERRED` dimension — documented as intentional, not fixed, since changing the feedback text wasn't in scope this milestone.
- `confidence` (per-evidence-item and overall) is a heuristic, not calibrated.
- `DifficultyPolicy` doesn't use any of the newly-plumbed dimension fields yet — the pipe exists, nothing flows through it meaningfully.
- Two extra DB writes per real evaluation — not a concern at current scale, worth knowing if this becomes a hot path.

---

## 13. Recommended next milestone

Proposed, not started. Two reasonable directions, both bounded:

**(a) Weakness/Learning signal upgrade** — `WeaknessService` currently only logs a topic+score pair on a weak answer. With real evidence now available (`EvaluationEvidenceItem` rows carrying missing concepts, topic-match failures, etc.), weakness tracking could become evidence-backed rather than a bare score log — directly serving the documentation's "distinguish one-off vs. persistent weakness" goal, using data this milestone now actually produces.

**(b) Question Engine, narrowly scoped** — question selection today is `random.choice` with a difficulty/topic filter. A first slice (not the full vision) could use the evidence now available — `missing_concepts` specifically — to bias selection toward questions covering concepts a candidate has actually missed, rather than pure randomness. This is a natural consumer of what this milestone just built.

Both are smaller than their full documented visions, in the same spirit as how this milestone and DifficultyPolicy were scoped. Waiting for your direction before starting either.

---

**Update: option (a) is done.** See `docs/WEAKNESS_TRACKING.md` and `docs/PHASE5_WEAKNESS_TRACKING_REPORT.md`. Weakness/strength classification is now evidence-backed, using exactly the dimensions this milestone marked AVAILABLE — `UserWeakArea`/`WeaknessService` were left fully intact, running alongside the new system rather than being replaced.
