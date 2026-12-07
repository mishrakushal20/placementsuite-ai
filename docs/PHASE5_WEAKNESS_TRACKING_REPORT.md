# Evidence-Backed Weakness Tracking — Phase 1 — Milestone Report

Committed on top of the accepted Evaluation/Evidence Engine milestone (`c2331cc`), itself on top of DifficultyPolicy (`7e652ab`), InterviewEngine (`cd0b482`), and Phase 0/1 (`00b41ed`). No unrelated part of the system was touched — `weakness_service.py`, `report_service.py`, `roadmap_service.py`, and `QuestionService` are all byte-for-byte unchanged.

---

## 1. Files changed

| File | Type |
|---|---|
| `backend/services/weakness_classifier.py` | **New** — `WeaknessClassifier`, `WeaknessDecision`, `resolve_conservative_topic` |
| `backend/tests/test_weakness_classifier.py` | **New** — 15 pure classifier unit tests |
| `backend/db/migrations/0004_weakness_signals.sql` | **New** — one-table migration |
| `docs/WEAKNESS_TRACKING_AUDIT.md` | **New** — pre-implementation audit (written first, per the brief) |
| `docs/WEAKNESS_TRACKING.md` | **New** — dedicated design/reference doc |
| `docs/PHASE5_WEAKNESS_TRACKING_REPORT.md` | **New** — this report |
| `backend/db/models.py` | Modified — added `WeaknessSignal` |
| `backend/services/interview_engine.py` | Modified — instantiates `WeaknessClassifier`, calls `_record_weakness_signals` after evaluation persistence |
| `backend/tests/test_interview_engine.py` | Modified — 6 new DB-backed integration tests appended |
| `docs/ARCHITECTURE.md` | Updated — weakness/strength signal flow added |
| `docs/PHASE4_EVALUATION_EVIDENCE_REPORT.md` | Updated — forward-pointing note |

**Zero changes** to `weakness_service.py`, `UserWeakArea`, `report_service.py`, `roadmap_service.py`, `profile_routes.py`, or any question-selection code.

---

## 2. Architecture changes

```
Answer → EvaluationResult (unchanged, previous milestone)
       → WeaknessClassifier.classify()  [new, pure, no DB]
           → List[WeaknessDecision]
       → InterviewEngine persists each as a WeaknessSignal row  [new, additive]
       → legacy extract_topic() + save_weak_area() still run too, on the same score<5 branch, unchanged
```

`InterviewEngine` remains the sole owner of transitions. `_record_weakness_signals` is called after every transition-relevant decision in `process_answer` has already been made — it has no return value that affects control flow, and (verified directly by a dedicated test) cannot touch `session.status`, `current_question`, `asked_questions`, or `failure_count`.

---

## 3. WeaknessDecision contract

```python
@dataclass
class WeaknessDecision:
    source: WeaknessSignalSource            # concept_coverage | relevance | structure
    classification: SignalClassification    # strength | weakness | neutral | unknown
    reason: str
    evidence_value: Optional[float]
    evidence_description: Optional[str]     # traceable back to the specific EvidenceItem
    confidence: float
    confidence_basis: str = "heuristic"     # never presented as calibrated
    topic: Optional[str] = None             # None = unknown, never fabricated
    question_id, evaluation_id, session_id, user_id: Optional[int]
    persistence_scope: str = "session"      # "persistent" (has topic) | "session" (doesn't)
```

One decision per classifiable dimension, never a blended verdict — a "relevant but shallow" answer produces two independent, possibly-disagreeing decisions. Full classification rules (the 0.7/0.3 bands, and why `structure=1.0` is `NEUTRAL` not `STRENGTH`) are in `docs/WEAKNESS_TRACKING.md`.

---

## 4. Evidence sources actually used

Exactly the three dimensions `LegacyEvaluationStrategy` marks `AVAILABLE`: `concept_coverage`, `relevance`, `structure`. Each `WeaknessDecision` also carries the specific `EvidenceItem` description that produced it (via `evidence_description`), not just the raw number — traceable back through `evaluation_id` to the full `AnswerEvaluation`/`EvaluationEvidenceItem` records from the previous milestone.

---

## 5. AVAILABLE vs. DEFERRED signals

**Used (AVAILABLE today):** `concept_coverage`, `relevance`, `structure` — same three as the Evaluation Engine milestone, no more, no less.

**Never used (DEFERRED):** `technical_correctness`, `conceptual_understanding`, `technical_depth`, `completeness`, `reasoning`, `examples`, `communication`, `consistency`. `WeaknessClassifier.classify()` only iterates the three sources it defines — a `DEFERRED` dimension is looked up, found not-`AVAILABLE`, and skipped with `continue`. No decision object is created for it at all, verified by `test_deferred_dimension_never_produces_a_decision` and `test_no_weakness_signals_for_deferred_dimensions` (which asserts every persisted row's `source` is one of the three allowed values).

---

## 6. Persistence changes

One new table, `weakness_signals` (`db/migrations/0004_weakness_signals.sql`). Denormalized `user_id`/`session_id`/`question_id` (matching this codebase's existing pattern), `topic` nullable (never `"General"`), `source`/`classification`/`evidence_value`/`evidence_description`/`confidence`/`confidence_basis`/`reason`/`persistence_scope` columns. No JSON blob, no dozen-table over-design — one normalized table that directly answers every question the brief listed (which topics, which question, which signal source, session vs. persistent, aggregatable by future code via a plain `GROUP BY`). No existing table modified. Back up before running the migration on a real database, as with every prior migration — I still don't have access to your live database to do that myself.

---

## 7. UserWeakArea compatibility approach

**Fully additive, zero risk.** `InterviewEngine` still calls `extract_topic()` and `save_weak_area()` on the exact same `score < 5` branch, producing byte-for-byte the same `UserWeakArea` rows (including the `"General"` fallback) as before this milestone. The new `_record_weakness_signals` call was added alongside, not instead of, that legacy call. `/roadmap` and `/report` were verified end-to-end (live HTTP requests) to return identical response shapes to before this milestone. `test_legacy_user_weak_area_still_written_alongside_new_signals` asserts both systems produce rows for the same weak answer, and that `get_user_weak_areas`/`get_weak_topics_list` (the exact functions `/roadmap` depends on) are untouched.

---

## 8. InterviewEngine integration

```python
eval_row = self._persist_evaluation(session, question, evaluation)
self._record_weakness_signals(session, question, evaluation, eval_row)   # new
# ... unchanged: legacy save_weak_area() on score < 5, transition logic ...
```

`WeaknessClassifier` is instantiated once in `__init__` (`self._weakness_classifier`), identical pattern to `DifficultyPolicy`. It receives only plain data (`EvaluationResult`, a topic string or `None`, and plain integer identifiers) — never a live ORM object it could mutate, verified by `test_classifier_never_receives_or_returns_orm_objects`.

---

## 9. Tests added + total test count

`test_weakness_classifier.py` — 15 pure tests (no DB):
1. `test_strong_concept_coverage_yields_strength`
2. `test_weak_concept_coverage_yields_weakness`
3. `test_relevant_but_insufficient_answer_yields_disagreeing_decisions`
4. `test_irrelevant_answer_yields_weakness_on_relevance`
5. `test_unknown_topic_is_preserved_as_none_not_fabricated`
6. `test_decisions_with_unknown_topic_have_session_scope_not_persistent`
7. `test_decisions_with_known_topic_have_persistent_scope`
8. `test_missing_dimensions_entirely_yields_no_decisions`
9. `test_available_dimension_with_no_value_yields_unknown_classification`
10. `test_deferred_dimension_never_produces_a_decision`
11. `test_multiple_classify_calls_produce_independent_decision_objects`
12. `test_identifiers_are_carried_through_unchanged`
13. `test_resolve_conservative_topic_never_returns_general_fallback`
14. `test_classifier_never_receives_or_returns_orm_objects`
15. `test_classification_is_deterministic_for_identical_input`

Plus 6 appended to `test_interview_engine.py` (DB-backed, since persistence/isolation/no-mutation need a real session):
16. `test_weakness_signals_are_persisted_against_correct_question`
17. `test_weakness_signals_use_unknown_topic_when_unattributable`
18. `test_no_weakness_signals_for_deferred_dimensions`
19. `test_weakness_signal_persistence_does_not_mutate_session_state`
20. `test_weakness_signals_cross_user_isolation`
21. `test_legacy_user_weak_area_still_written_alongside_new_signals`

All 12 of your specified scenarios are covered (several map to more than one test, e.g. "unknown topic" got 3: resolution, session-scope, and the negative "never General" check).

**Total: 79 tests passed** (58 from prior milestones + 21 new), run 3 consecutive times with zero flakiness. Also independently verified via live HTTP requests that `/roadmap` and `/report` are byte-for-byte unchanged.

---

## 10. Limitations / deferred items

All stated in `docs/WEAKNESS_TRACKING.md`:

- Only 3 of 11 dimensions can ever produce a signal (bounded by the Evaluation Engine's own current honesty).
- Classification thresholds (0.7/0.3) are hand-picked, not calibrated.
- `resolve_conservative_topic` still only recognizes 3 keyword-based topics — most questions will have `topic=None`, which is honest but limits how much lands in the "persistent" scope today. Real coverage needs a `QuestionBank` topic column (Question Engine territory, explicitly deferred).
- No aggregation, mastery estimate, or "one-off vs. persistent weakness" distinction yet — this milestone only produces the raw structured signals; aggregating them is future work.
- `report_service.py`'s separate, duplicate topic classifier remains unreconciled — pre-existing, documented in the audit, not fixed here (out of scope).
- `confidence` remains a heuristic, explicitly labeled as such.

---

## 11. Recommended next milestone

Proposed, not started. Given what now exists (structured evaluation evidence + structured weakness/strength signals, both queryable and traceable), two bounded options:

**(a) Weakness aggregation / trend view** — a read-only aggregation layer over `WeaknessSignal` (e.g., "how has this user's `Python`/`concept_coverage` classification trended across their last N answers") — directly serving the master documentation's "distinguish one-off vs. persistent weakness" goal, using data this milestone now actually produces, without touching question selection or `InterviewEngine` at all.

**(b) Question Engine, narrowly scoped** — now that `WeaknessSignal` exists, a first slice could bias question selection toward topics/sources with recorded weakness — but only as a follow-up milestone, since this one was explicitly instructed not to touch question selection.

Waiting for your direction before starting either.

---

## Update (Question Engine Phase 1, approved and completed)

Option (b) above was approved and completed as "Question Engine — Phase 1: Deterministic Question Selection Policy." It was done **conservatively, not as active weak-topic biasing**: `WeaknessSignal` data is aggregated (via a new `_sufficiently_weak_topics()` helper, requiring ≥2 independent answers per topic) and threaded through to the new `QuestionSelectionPolicy` as `weak_topics`, but it is surfaced only as evidence/traceability — it does not filter or bias which question gets selected. True weak-topic-driven selection remains explicitly deferred to a future, opt-in milestone. See `docs/QUESTION_ENGINE.md` for the full design and `docs/PHASE6_QUESTION_ENGINE_REPORT.md` for the completion report.
