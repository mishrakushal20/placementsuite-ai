# Evidence-Backed Weakness Tracking — Phase 1

`backend/services/weakness_classifier.py`

**This milestone does not build a mastery model, a candidate intelligence engine, or anything that "understands" a candidate.** It builds the first honest layer between the Evaluation/Evidence Engine and any future intelligence: turning an `EvaluationResult`'s AVAILABLE dimensions into structured, traceable strength/weakness signals, persisted normalized, with topics attributed conservatively. Aggregation, trend analysis, and using any of this to change question selection are all future work.

## What this does NOT do

- Does not change question selection in any way (`QuestionService`/`get_next_question` are untouched).
- Does not let `WeaknessClassifier` or the persistence step influence `InterviewEngine`'s transitions — it's called after every transition decision has already been made, purely to record.
- Does not aggregate signals into a mastery score, a trend, or a "this topic is resolved" judgment. That's explicitly deferred (see "What remains deferred").
- Does not claim understanding, correctness, personality, or anything beyond what `EvaluationResult` marks AVAILABLE.
- Does not replace `UserWeakArea` or `/roadmap`. Both are untouched.

## Audit findings this milestone is built on

Full audit in `docs/WEAKNESS_TRACKING_AUDIT.md`. Key findings:

- Topic attribution today comes entirely from `weakness_service.extract_topic()`, a 3-keyword classifier over raw question text — **not** from any `QuestionBank`/`InterviewQuestion` column (neither table has one).
- `extract_topic()`'s `"General"` fallback is a manufactured default, not a real classification, but it's baked into `UserWeakArea`'s existing semantics and `/roadmap`'s API — left untouched for compatibility.
- `UserWeakArea` only ever logs weak instances (score < 5) — no strength has ever been recorded before this milestone.
- `report_service.py` has a second, independent, near-duplicate topic classifier — a pre-existing inconsistency, out of scope here.

## WeaknessDecision contract

```python
@dataclass
class WeaknessDecision:
    source: WeaknessSignalSource            # concept_coverage | relevance | structure
    classification: SignalClassification    # strength | weakness | neutral | unknown
    reason: str
    evidence_value: Optional[float]         # the dimension's raw AVAILABLE value
    evidence_description: Optional[str]     # the matching EvidenceItem's description, for traceability
    confidence: float
    confidence_basis: str = "heuristic"     # always "heuristic" today — never presented as calibrated
    topic: Optional[str] = None             # None = unknown/ambiguous, never fabricated
    question_id, evaluation_id, session_id, user_id: Optional[int]
    persistence_scope: str = "session"      # "persistent" (has a topic) or "session" (doesn't)
```

One `WeaknessDecision` per AVAILABLE, classifiable dimension — never one blended verdict. A "relevant but shallow" answer produces two decisions (relevance → strength, concept coverage → weakness) that are allowed to disagree, which is more honest than forcing them into one number.

## Classification rules

Hand-picked bands, explicitly not calibrated:

- **`concept_coverage` / `relevance`** (0.0-1.0 values): `>= 0.7` → `STRENGTH`, `<= 0.3` → `WEAKNESS`, otherwise `NEUTRAL`.
- **`structure`** (effectively binary — has a real sentence or not): `0.0` → `WEAKNESS` ("lacked explanatory structure"); `1.0` → `NEUTRAL`, explicitly **not** `STRENGTH` — having one real sentence is a baseline, not an achievement, and this classifier does not inflate a weak proxy into a positive claim.
- **`UNKNOWN`** is reserved for a dimension marked `AVAILABLE` but with no usable value (a defensive, not-expected-to-happen case with the real evaluator) — distinct from a `DEFERRED` dimension, which never reaches classification at all (see below).

## DEFERRED dimensions never become a claim

`WeaknessClassifier.classify()` iterates only the three sources it defines (`concept_coverage`, `relevance`, `structure`). For each, it looks up the matching `EvaluationResult` dimension and **skips entirely** — no decision object at all, not even an "unknown" one — unless that dimension's status is `AVAILABLE`. `TECHNICAL_CORRECTNESS`, `CONCEPTUAL_UNDERSTANDING`, and the other five dimensions the Evaluation Engine marks `DEFERRED` never appear in a `WeaknessSignal` row, ever, today. Enforced by `test_deferred_dimension_never_produces_a_decision` and `test_missing_dimensions_entirely_yields_no_decisions`.

## Topic handling

`resolve_conservative_topic(question_text)` — same three-keyword table as `extract_topic()`, but returns `None` instead of `"General"` when nothing matches. This is a deliberate divergence, not an oversight: `"General"` is a legacy compatibility default for `UserWeakArea`, and this new layer must not inherit a fabricated bucket. When topic is `None`, `persistence_scope` is set to `"session"` (recorded, but not something a future engine should aggregate by topic, since there isn't one) rather than `"persistent"`.

## Persistence

One new table, `weakness_signals` (see `db/migrations/0004_weakness_signals.sql`) — not a JSON blob, not a dozen tables. Columns map directly onto `WeaknessDecision`'s fields, with `user_id`/`session_id`/`question_id` denormalized (matching the existing `UserWeakArea`/`AnswerEvaluation` pattern in this codebase) so isolation queries need no join.

This supports, today, without any further schema work:
- "Which topics produced weakness/strength evidence?" — `WHERE topic = ? AND classification = ?`
- "Which question/answer produced this evidence?" — `question_id`, joined to `InterviewQuestion.answer_text`
- "Was this based on concept coverage, relevance, or structure?" — `source`
- "Is this session-specific or persistent?" — `persistence_scope`
- "Can a future engine aggregate repeated evidence?" — yes, by grouping rows on `(user_id, topic, source)`; no aggregation table was built in this milestone, deliberately (see "What remains deferred").

## UserWeakArea compatibility

**Zero changes to `weakness_service.py`, `UserWeakArea`, `/roadmap`, or `/report`.** `InterviewEngine` still calls `extract_topic()` + `save_weak_area()` exactly as before, on the exact same `score < 5` branch, producing the exact same rows with the exact same `"General"` fallback semantics. The new `WeaknessSignal` system is populated by a separate call (`_record_weakness_signals`), added alongside the legacy call, not replacing it. Verified by `test_legacy_user_weak_area_still_written_alongside_new_signals` and a live end-to-end check that `/roadmap` and `/report` return identical shapes to before this milestone.

## InterviewEngine integration

```python
eval_row = self._persist_evaluation(session, question, evaluation)
self._record_weakness_signals(session, question, evaluation, eval_row)
# ... existing legacy save_weak_area() call on score < 5, unchanged ...
# ... existing transition logic (follow-up / next question / completion), unchanged ...
```

`_record_weakness_signals` runs after the evaluation is persisted and has no return value the caller uses — it cannot influence anything downstream even if it tried. It never touches `session.status`, `session.current_question`, `session.asked_questions`, or `session.failure_count`; those are all decided by code earlier in `process_answer`, independent of this call. Verified directly by `test_weakness_signal_persistence_does_not_mutate_session_state`, which calls `_persist_evaluation`/`_record_weakness_signals` in isolation and asserts the session row is byte-for-byte unchanged.

`WeaknessClassifier`, like `DifficultyPolicy`, is instantiated once in `InterviewEngine.__init__` and never given DB access — it is a pure function from `(EvaluationResult, topic)` to `List[WeaknessDecision]`.

## Known limitations

- Only 3 of 11 evaluation dimensions can ever produce a weakness/strength signal — exactly the ones the Evaluation Engine currently marks `AVAILABLE`.
- Classification thresholds (0.7 / 0.3) are hand-picked bands, not calibrated against any ground truth.
- `resolve_conservative_topic` still only recognizes 3 keyword-based topics; most questions will have `topic=None` today, which is honest but means most signals land in `persistence_scope="session"` rather than `"persistent"` — real topic coverage needs the deferred `QuestionBank` topic-column work (Question Engine territory).
- No aggregation, mastery estimate, or "improving vs. persistent weakness" distinction exists yet — this milestone only produces the raw, structured signals a future engine would aggregate.
- `report_service.py`'s separate topic classifier remains unreconciled with either `extract_topic()` or `resolve_conservative_topic()` — pre-existing, documented, not fixed here.
- `confidence` is a heuristic (distance from the ambiguous midpoint), explicitly labeled via `confidence_basis="heuristic"`, not a calibrated probability.
