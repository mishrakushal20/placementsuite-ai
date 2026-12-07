# Question Engine — Phase 1: Deterministic Question Selection Policy — Milestone Report

Committed on top of the accepted Weakness Tracking milestone (`67b6ee7`), itself on top of Evaluation/Evidence Engine, DifficultyPolicy, InterviewEngine, and Phase 0/1. No unrelated part of the system was touched — `weakness_service.py`, `report_service.py`, `roadmap_service.py`, `difficulty_policy.py`, and `FollowupService` are all byte-for-byte unchanged.

---

## 1. Audit findings

Full detail in `docs/QUESTION_ENGINE_AUDIT.md`, written before any code changes. Highlights:

- `services/question_service.py`'s `generate_question()` and `get_next_question()` are **byte-for-byte identical in logic** (pure duplication, not two strategies) — both filter `QuestionBank` by `role ILIKE` + exact `difficulty`, optionally narrow by `question_text ILIKE topic`, exclude already-asked text, then `random.choice()`. Not consolidated in this milestone: both still have live legacy callers (weak-topic routing, the deprecated `/next` path) this milestone was told not to touch.
- Exactly 6 call sites select primary questions across `InterviewEngine`; this milestone targets exactly 2 of them (`start()`'s default branch, `_select_next_question`'s default/non-weak-topic branch). The other 4 (weak-topic routing, resume branch, the failure-fallback escape hatch, and the deprecated `/next` path) are confirmed untouched.
- `QuestionBank` has no `topic`/`category` column — confirmed identical to the prior Weakness Tracking audit finding. Any "topic" is derived from question text via keyword matching.
- `order_number`/`asked_questions` mechanics are unchanged and reused as-is.
- Follow-ups were already fully structurally separate from primary selection (`is_followup`/`parent_question_id` on `InterviewQuestion`, never a `QuestionBank` concept).
- `DifficultyPolicy`'s existing relationship to selection (`_select_next_question` already calls `decide()` and passes `target_difficulty` into the selection call) already matches the target architecture — confirmed zero need to change `difficulty_policy.py`.
- `/interview/next` is confirmed still deprecated, still delegating to `legacy_advance_deprecated`, still zero known callers, and untouched by this milestone.

---

## 2. Files changed

| File | Type |
|---|---|
| `backend/services/question_selection_policy.py` | **New** — `QuestionSelectionPolicy`, `QuestionSelectionContext`, `QuestionCandidate`, `QuestionSelectionDecision`, `SelectionStrategy` |
| `backend/tests/test_question_selection_policy.py` | **New** — 16 pure policy unit tests (no DB) |
| `docs/QUESTION_ENGINE_AUDIT.md` | **New** — pre-implementation audit (written first) |
| `docs/QUESTION_ENGINE.md` | **New** — dedicated design/reference doc |
| `docs/PHASE6_QUESTION_ENGINE_REPORT.md` | **New** — this report |
| `backend/services/interview_engine.py` | Modified — instantiates `QuestionSelectionPolicy`; `start()`'s default branch and `_select_next_question`'s default branch now build a `QuestionSelectionContext` and call `select()` instead of `generate_question()`/`get_next_question()`; two new helpers added: `_eligible_question_candidates()`, `_sufficiently_weak_topics()` |
| `backend/tests/test_interview_engine.py` | Modified — 6 new DB-backed integration tests appended |
| `docs/ARCHITECTURE.md` | Updated — "Question selection" flow section + `QuestionSelectionPolicy` row in the service-boundary table |
| `docs/PHASE5_WEAKNESS_TRACKING_REPORT.md` | Updated — forward-pointing note |

**Zero changes** to `question_service.py`, `QuestionBank`'s schema, `UserWeakArea`, `difficulty_policy.py`, `FollowupService`/`_create_followup`, `/interview/next`'s behavior, or any API response shape.

---

## 3. `QuestionSelectionContext` contract

```python
@dataclass
class QuestionSelectionContext:
    session_id: int
    role: str
    stage: str
    current_difficulty: str
    asked_question_texts: List[str] = field(default_factory=list)
    topic_hint: Optional[str] = None       # informational only
    weak_topics: List[str] = field(default_factory=list)  # informational only
    preferred_topic: Optional[str] = None  # the only field that filters
```

No evaluation-dimension data, no ORM objects, no DB handle — structurally, a `DEFERRED` dimension cannot reach the policy because nothing about evaluation dimensions is on this contract at all.

---

## 4. `QuestionSelectionDecision` contract

```python
@dataclass
class QuestionSelectionDecision:
    selected_question_id: Optional[int]      # None only for EXHAUSTED
    strategy: SelectionStrategy              # TOPIC_MATCHED | DIFFICULTY_ONLY | EXHAUSTED
    reason: str
    evidence: List[str]
    confidence: Optional[float] = None       # None for EXHAUSTED — never fabricated
    confidence_basis: Optional[str] = None   # always "heuristic" when confidence is set
    fallback_reason: Optional[str] = None    # e.g. "pool_exhausted"
```

---

## 5. `SelectionPolicy` logic

Pure, stateless, deterministic. Steps, in order:

1. Exclude already-asked candidates by text (reusing `InterviewEngine`'s existing exclusion mechanism). Empty result → `EXHAUSTED`, `fallback_reason="pool_exhausted"`, `selected_question_id=None`, no confidence.
2. If `preferred_topic` is set, narrow to candidates whose resolved `topic` equals it exactly (`None` never matches). A match → `TOPIC_MATCHED`, deterministic pick among the matches. No match → fall through to step 3, with the fallback recorded in `evidence`.
3. Deterministic pick among all remaining eligible candidates → `DIFFICULTY_ONLY`.
4. Tie-break: `min(candidates, key=lambda c: c.id)` — lowest `QuestionBank` id, never random, never weighted. Verified deterministic across repeated calls with identical input (`test_deterministic_selection_for_identical_inputs`, `test_start_uses_deterministic_selection_not_random`).

The policy takes no `db`/`session` parameter anywhere in its signature (`test_policy_has_no_database_handle`) and does not mutate the `context` or `candidates` it receives (`test_policy_does_not_mutate_context_or_candidates`).

---

## 6. Weakness-signal integration

`InterviewEngine._sufficiently_weak_topics(user_id, minimum_signals=2)` aggregates `WeaknessSignal` rows per topic using `COUNT(DISTINCT question_id) >= minimum_signals` — deliberately **not** a raw row count, because one weak answer can produce multiple `WeaknessSignal` rows (one per weak dimension), and counting rows would let a single answer satisfy a "≥2 signals" threshold. This was caught by `test_sufficiently_weak_topics_requires_multiple_signals`, which asserts the default threshold excludes a topic backed by only one answer while `minimum_signals=1` includes it.

The result feeds `QuestionSelectionContext.weak_topics`, which the policy only ever appends to `evidence` — **it never sets `preferred_topic` or filters candidates in this milestone.** This satisfies the explicit requirement that "one weak signal must never force a repeat/topic": nothing in `InterviewEngine` derives a `preferred_topic` from weakness data at all, so there is no active biasing to even reason about.

---

## 7. `DifficultyPolicy` relationship

Unchanged — `difficulty_policy.py` has zero lines touched. `_select_next_question` still calls `self._difficulty_policy.decide(signals)` first and passes `decision.target_difficulty.value` into `_eligible_question_candidates(role, difficulty)` as the difficulty filter. `QuestionSelectionPolicy` never re-derives or second-guesses difficulty; it trusts the supplied candidate pool. The combined transition reason concatenates both decisions' `reason`s into one `InterviewTransitionEvent` — not a duplicate event.

---

## 8. Follow-up handling

Not touched. `_create_followup`/`FollowupService` are unchanged. `QuestionCandidate` has no `is_followup`/`parent_question_id` field, so a follow-up (which only ever exists as an `InterviewQuestion` row, never a `QuestionBank` row) cannot structurally appear as a candidate. Verified by `test_policy_has_no_concept_of_followups` (structural) and `test_followups_are_never_selected_as_primary_candidates` (DB-backed integration — confirms a real follow-up row's text/id never appears among `_eligible_question_candidates()`'s output).

---

## 9. Compatibility impact

- `/interview/start` and `/interview/answer` response shapes: unchanged.
- `/interview/next`: unchanged — still deprecated, still delegates to `legacy_advance_deprecated`, still uses `generate_question()` with hardcoded `"easy"` exactly as before.
- `QuestionBank` schema: unchanged.
- `UserWeakArea`: unchanged.
- No new tables/migrations — `QuestionSelectionPolicy` has no persistence of its own.
- Weak-topic routing (`ENABLE_WEAK_TOPIC_ROUTING`, disabled by default) and the failure-fallback escape hatch: unchanged, left on their pre-existing code paths.

---

## 10. Tests added

**16 pure policy unit tests** (`test_question_selection_policy.py`, no DB):
1. `test_already_asked_questions_are_excluded`
2. `test_only_supplied_candidates_are_considered_no_cross_difficulty_leak`
3. `test_deterministic_selection_for_identical_inputs`
4. `test_reliable_topic_match_is_respected`
5. `test_unknown_topic_candidate_never_matches_a_preferred_topic`
6. `test_no_preferred_topic_means_no_topic_filtering_at_all`
7. `test_weak_topics_are_surfaced_as_evidence_but_do_not_filter_or_force_selection`
8. `test_policy_has_no_access_to_evaluation_dimensions_at_all`
9. `test_policy_has_no_concept_of_followups`
10. `test_policy_does_not_mutate_context_or_candidates`
11. `test_policy_has_no_database_handle`
12. `test_context_is_scoped_per_session_not_shared`
13. `test_fallback_to_difficulty_only_when_preferred_topic_has_no_match`
14. `test_exhausted_when_no_candidates_at_all`
15. `test_confidence_is_explicitly_labeled_heuristic_when_present`
16. `test_exhausted_decision_has_no_fabricated_confidence`

**6 DB-backed integration tests** (`test_interview_engine.py`):
1. `test_eligible_candidates_reflect_actual_question_bank_rows`
2. `test_start_uses_deterministic_selection_not_random`
3. `test_sufficiently_weak_topics_requires_multiple_signals`
4. `test_sufficiently_weak_topics_cross_user_isolation`
5. `test_question_selection_does_not_mutate_session_before_engine_commits`
6. `test_followups_are_never_selected_as_primary_candidates`

All 12 of your specified scenarios are covered (several map to more than one test — e.g. "already-asked exclusion" is covered both by a pure unit test and implicitly by the determinism/integration tests).

**Total: 101 tests passed** (79 from prior milestones + 22 new: 16 policy + 6 integration), run 3 consecutive times with zero flakiness.

---

## 11. Limitations

- Deterministic tie-break by lowest id means, absent a topic preference, the lowest-id question in a role/difficulty bucket tends to be picked first across many sessions until excluded by `asked_question_texts`. This trades unpredictability for repeatability, which was this milestone's explicit goal — not intended as the final long-term strategy.
- `topic_hint`/`weak_topics`/`preferred_topic` on `QuestionSelectionContext` are a deliberate seam for a future milestone; today only `preferred_topic` has any effect, and nothing in `InterviewEngine` ever sets it.
- Topic resolution reuses `resolve_conservative_topic()` (keyword-matching against question text) — `QuestionBank` still has no structured `topic` column, so topic coverage is only as good as that keyword list.
- `generate_question`/`get_next_question` duplication remains unconsolidated (documented, not fixed — both still have live legacy callers out of this milestone's scope).

---

## 12. Recommended next milestone

Proposed, not started. Given what now exists (a deterministic selection policy with an already-wired-but-inert `weak_topics`/`preferred_topic` seam), one bounded option:

**Weakness-aware selection, opt-in and tested** — behind an explicit, off-by-default flag (mirroring `ENABLE_WEAK_TOPIC_ROUTING`'s pattern), have `InterviewEngine` set `QuestionSelectionContext.preferred_topic` from `_sufficiently_weak_topics()` when the flag is on, with its own dedicated test suite proving it still respects every conservative constraint already enforced here (no single-signal forcing, no fabricated topics, `DEFERRED` dimensions still unreachable). This would be purely additive — the flag defaults off, so today's deterministic-but-topic-unaware behavior stays the default until you explicitly approve turning it on.

Waiting for your direction before starting this or anything else.
