# Question Engine — Phase 2: Opt-In Weakness-Aware Selection — Milestone Report

Committed on top of the accepted Question Engine Phase 1 milestone (`8af63c4`). No unrelated part of the system was touched — `question_selection_policy.py`, `weakness_classifier.py`, `difficulty_policy.py`, `FollowupService`, `QuestionBank`'s schema, and `UserWeakArea` are all byte-for-byte unchanged.

---

## 1. Audit findings

Full detail in `docs/QUESTION_ENGINE_PHASE2_AUDIT.md`, written before any code changes. Highlights:

- `QuestionSelectionContext`/`QuestionSelectionDecision` already had everything Phase 2 needed (`preferred_topic`, `weak_topics`, `strategy`, `fallback_reason`) — no contract changes were necessary.
- `QuestionSelectionPolicy.select()` already implemented the full "exclude asked → attempt preferred topic → fall back deterministically → never fail when a normal eligible question exists" sequence the brief asked for, entirely unmodified from Phase 1. Confirmed by re-reading the policy and all 16 of its existing tests.
- `_sufficiently_weak_topics()` already satisfied every aggregation constraint restated in the brief (distinct-answer counting, weakness-only classification, non-null topic, DEFERRED dimensions structurally excluded upstream). No logic change was needed there either — only a determinism improvement (sorting, see below).
- The one real gap: nothing in `InterviewEngine` ever set `preferred_topic` from `weak_topics`. This was the entire scope of Phase 2's actual code change.
- Exactly one call site needed modification: `_select_next_question`'s default (non-legacy) branch. `start()`'s default branch was confirmed out of scope — there is no prior answer yet at `start()` time.
- Topic resolution confirmed to use the identical `resolve_conservative_topic()` function on both the weak-signal side and the candidate side — a match is the same 3-keyword classifier agreeing with itself, not two different heuristics coincidentally lining up.
- All existing tests (16 policy + 26 engine, 101 total at the time of audit) were reviewed and confirmed to require no changes.

---

## 2. Files changed

| File | Type |
|---|---|
| `docs/QUESTION_ENGINE_PHASE2_AUDIT.md` | **New** — pre-implementation audit |
| `docs/PHASE7_QUESTION_ENGINE_PHASE2_REPORT.md` | **New** — this report |
| `backend/tests/test_question_engine_phase2.py` | **New** — 14 DB-backed integration tests |
| `backend/core/config.py` | Modified — added `ENABLE_WEAKNESS_AWARE_SELECTION` flag (default off) |
| `backend/tests/conftest.py` | Modified — pins the new flag to `"false"` for the test suite, matching the existing `ENABLE_WEAK_TOPIC_ROUTING` pattern |
| `backend/services/interview_engine.py` | Modified — `_select_next_question`'s default branch now computes `preferred_topic` from `_sufficiently_weak_topics()` under the flag, and the recorded `selection_reason` distinguishes 4 outcomes; `_sufficiently_weak_topics()` now returns a sorted list (ordering only, no logic change) |
| `docs/QUESTION_ENGINE.md` | Updated — new "Opt-in weakness-aware selection (Phase 2)" section, "Limitations" bullet updated |
| `docs/ARCHITECTURE.md` | Updated — "Question selection" section extended with the Phase 2 wrinkle |

**Zero changes** to `question_selection_policy.py`, `weakness_classifier.py`, `difficulty_policy.py`, `question_service.py`, `QuestionBank`'s schema, `UserWeakArea`, `FollowupService`, `start()`'s selection branch, the legacy `ENABLE_WEAK_TOPIC_ROUTING` path, the failure-fallback escape hatch, or `/interview/next`.

---

## 3. Opt-in mechanism

`ENABLE_WEAKNESS_AWARE_SELECTION` in `backend/core/config.py`, read from the environment exactly like the pre-existing `ENABLE_WEAK_TOPIC_ROUTING`:

```python
ENABLE_WEAKNESS_AWARE_SELECTION: bool = os.environ.get(
    "ENABLE_WEAKNESS_AWARE_SELECTION", "false"
).lower() in ("1", "true", "yes")
```

- **Default:** off (`"false"`), including in the test suite.
- **Controlled by:** an environment variable — the codebase's existing, only configuration mechanism for behavioral flags. No new mechanism was introduced.
- **What enabling it changes:** exactly one thing — `_select_next_question`'s default branch populates `QuestionSelectionContext.preferred_topic` from weakness evidence instead of leaving it `None`.
- **What enabling it does NOT change:** everything else — see "Files changed" above for the explicit zero-change list. Verified by `test_flag_off_weakness_signals_do_not_affect_selection`, which seeds abundant (5-answer) Python weakness evidence and confirms the flag being off makes it completely inert.

---

## 4. Aggregation behavior

Unmodified logic; one ordering change. `_sufficiently_weak_topics(user_id, minimum_signals=2)` still requires `COUNT(DISTINCT question_id) >= 2` per topic, filtered to `classification == "weakness"` and `topic IS NOT NULL`. The only change is that its return value is now `sorted(...)` rather than raw query order, so that "the first topic" (used to pick a single `preferred_topic` when multiple qualify) is reproducible across runs/databases rather than incidentally stable within one process. This is an ordering fix, not an aggregation-logic change, and is covered indirectly by `test_weakness_preferred_selection_is_deterministic_across_identical_sessions` (two independent users with identical evidence get the identical preferred topic and the identical final selection).

---

## 5. Preferred-topic behavior

When the flag is on and `_sufficiently_weak_topics()` returns at least one topic, the first (sorted) topic becomes `context.preferred_topic` for that one call. `QuestionSelectionPolicy.select()` — completely unmodified — then:

1. Excludes already-asked candidates first (by text), as it always has.
2. Tries to match `preferred_topic` among what remains; a match → `TOPIC_MATCHED`, deterministic lowest-id pick among matches.
3. No match (or no preference given) → deterministic lowest-id pick among all remaining eligible candidates → `DIFFICULTY_ONLY`.
4. Nothing eligible at all → `EXHAUSTED` — the only way this milestone's preference-handling can end in "no question", and it is exactly as likely with or without a preference, since the preference only narrows, never restricts, the already-eligible set.

A weakness preference never makes selection fail when a normal eligible question exists — verified by `test_preferred_topic_candidate_unavailable_falls_back_deterministically` and `test_already_asked_preferred_topic_questions_are_excluded`.

---

## 6. Topic matching behavior

No new topic classifier was introduced, per the explicit instruction. `preferred_topic` and every `QuestionCandidate.topic` are both resolved by the same, unmodified `resolve_conservative_topic()` (3 keywords: `python`, `sql`, `machine learning`; `None` otherwise) — so a match is the same classifier agreeing with itself on two different pieces of text, not two separate heuristics being reconciled. Because `QuestionBank` still has no structured topic column, most real-world questions will resolve to `topic=None` on both sides, meaning a preferred-topic match will often find nothing and safely fall through to ordinary selection — stated plainly as a limitation, not hidden or worked around with a new classifier. Adding a structured topic column was explicitly out of scope and not attempted.

---

## 7. Fallback behavior

Two layers, both already proven in Phase 1 and re-confirmed here:

1. **Within the policy** (unmodified): no preferred-topic match → `DIFFICULTY_ONLY` with the fallback recorded in `evidence`.
2. **Within `InterviewEngine`** (unmodified): a genuinely empty eligible pool (independent of any topic preference) → the same "no more questions available" completion Phase 1 already produced.

Phase 2 adds no new fallback mechanism — it only exercises the existing one from a new (preference-driven) starting point.

---

## 8. `InterviewEngine` integration

Exactly one method changed: `_select_next_question`. In its default branch, `preferred_topic` is computed (flag-gated) right after `weak_topics` is computed, and passed into the same `QuestionSelectionContext` construction that already existed. No new helper method was added — `_eligible_question_candidates()` and `_sufficiently_weak_topics()` are called exactly as in Phase 1. `InterviewEngine` remains the sole owner of all state transitions: `QuestionSelectionPolicy.select()` is still a pure proposal with no DB access, and all mutation (the new `InterviewQuestion` row, `current_question`/`asked_questions` updates, the commit, the `InterviewTransitionEvent`) happens exactly where it always did, after the decision is returned. Verified directly by `test_weakness_preferred_selection_does_not_mutate_session_before_commit`.

---

## 9. Observability / event changes

No new event table, no schema change. The existing free-text `reason` string (written via the unmodified `_record_event`/`InterviewTransitionEvent`) now distinguishes four outcomes for the default selection branch:

| Outcome | Reason fragment |
|---|---|
| Flag off | `"weakness-aware selection disabled"` |
| Flag on, no sufficiently-weak topic | `"no sufficiently-weak topic, normal selection"` |
| Flag on, preference matched | `"weakness-preferred topic 'X' matched"` |
| Flag on, preference set but no eligible match | `"weakness-preferred topic 'X' had no eligible match, fell back"` |

This is built entirely from `QuestionSelectionDecision.strategy` (already existed) — Phase 2 only decides how to phrase it into the one reason string that was already being written.

---

## 10. Tests added + total

**14 new DB-backed integration tests** (`backend/tests/test_question_engine_phase2.py`):
1. `test_flag_off_weakness_signals_do_not_affect_selection`
2. `test_flag_on_insufficient_evidence_falls_back_to_normal_selection`
3. `test_flag_on_single_weak_answer_does_not_trigger_preference`
4. `test_flag_on_multiple_distinct_weak_answers_enables_preference`
5. `test_multiple_weak_dimensions_same_answer_do_not_trigger_preference`
6. `test_preferred_topic_candidate_exists_is_selected`
7. `test_preferred_topic_candidate_unavailable_falls_back_deterministically`
8. `test_already_asked_preferred_topic_questions_are_excluded`
9. `test_unattributable_weak_signal_never_becomes_a_preference`
10. `test_deferred_dimensions_can_never_produce_a_weakness_based_preference`
11. `test_weakness_preference_never_selects_wrong_difficulty_candidate`
12. `test_weakness_preferred_selection_does_not_mutate_session_before_commit`
13. `test_weakness_preference_cross_user_isolation`
14. `test_weakness_preferred_selection_is_deterministic_across_identical_sessions`

All 15 of the brief's listed scenarios are covered (scenario 15, "existing suite remains green", is the full-suite run below rather than a standalone test).

**Total: 115 tests passed** (101 from prior milestones + 14 new), run 3 consecutive times with zero flakiness.

---

## 11. Limitations

- Still no structured `QuestionBank.topic` column — `preferred_topic` matching is only as good as the same 3-keyword `resolve_conservative_topic()` classifier Phase 1 used, so most questions will not have a resolvable topic on either side and the preference will frequently fall back to ordinary selection. This is the honest consequence of not fabricating topic metadata, not a bug.
- Still no mastery model — "sufficiently weak" is the same simple ≥2-distinct-answers threshold from Phase 1; no recency weighting, no decay, no distinction between "still weak" and "was weak once, now improved."
- When more than one topic simultaneously qualifies as sufficiently weak, only the first (sorted alphabetically) is used as the preference for a given selection call — there is no multi-topic blending or ranking by weakness severity.
- `start()`'s selection branch still never considers weakness evidence (by design — there is no prior answer at that point in this interview).
- No cooldown/rotation logic was added; not needed, since a satisfied preference consumes a real, now-excluded question — but if a future milestone's usage pattern ever needs explicit pacing, that remains a deferred, separately-scoped idea.

---

## 12. Recommended next milestone

Proposed, not started. Two reasonable directions, both narrowly scoped:

**(a) Structured `QuestionBank` topic metadata** — adding a real `topic`/`category` column (migrated, backfilled conservatively, never fabricated for existing rows without a reliable signal) would let both `preferred_topic` matching and weak-topic aggregation move off keyword-matching entirely. This is the single highest-leverage fix for the "most questions resolve to no topic" limitation above, but it's a schema change and deserves its own scoped review rather than folding into this one.

**(b) Multi-topic weighted preference** — if evidence shows a user often has 2+ simultaneously-qualifying weak topics, a small ranking (e.g. by weak-answer count, still deterministic) instead of "first alphabetically" could make the preference more representative — but only worth doing once real usage data suggests the current simple tie-break actually matters in practice.

Waiting for your direction before starting either or anything else.
