# InterviewEngine Migration — Milestone Report

Baseline preserved as before: this milestone is committed on top of the accepted Phase 0/1 commit (`00b41ed`), itself on top of the untouched `baseline-pre-phase0` tag. Nothing in Phase 0/1 was modified except where explicitly noted below (the ownership helpers moved location; their behavior is identical).

---

## 1. Architecture before vs. after

**Before:** `/interview/answer` and `/interview/next` each contained their own inline implementation of "what happens next" — claim/validate/evaluate/weak-area/failure-fallback/follow-up/adaptive-difficulty/next-question/completion, all as route-handler code. No single component owned a transition; no record existed of what the system decided or why.

**After:** `services/interview_engine.py` is the only component that decides or persists an interview state transition. Both routes are thin: authenticate → call one `InterviewEngine` method → serialize its result. `/interview/next`'s own logic was replaced with a call into `InterviewEngine.legacy_advance_deprecated`, so there is exactly one implementation of "pick a next question," not two. See `docs/ARCHITECTURE.md` for the full before/after diagram and the state transition diagram.

---

## 2. Files changed

| File | Type |
|---|---|
| `backend/services/interview_engine.py` | **New** — the engine |
| `backend/tests/test_interview_engine.py` | **New** — 12 dedicated unit tests |
| `backend/db/migrations/0002_phase2_transition_events.sql` | **New** — audit table migration |
| `backend/docs/ARCHITECTURE.md` | **New** — architecture reference |
| `backend/db/models.py` | Modified — added `InterviewTransitionEvent` |
| `backend/routes/interview_routes.py` | Rewritten — thin layer over the engine (271 lines, down from a route file that mixed transport and business logic) |

`backend/tests/test_phase1_scenarios.py` and everything else from Phase 0/1 is **unchanged**.

---

## 3. InterviewEngine design

One class, constructed per-request with the request's DB session:

```python
class InterviewEngine:
    def __init__(self, db: Session): ...
    def start(self, user, role, company, difficulty) -> InterviewTransitionResult
    def process_answer(self, user, question_id, answer_text) -> InterviewTransitionResult
    def legacy_advance_deprecated(self, user, session_id) -> InterviewTransitionResult
```

Plus module-level ownership helpers (`get_owned_session`, `get_owned_question`) moved here from the route file, since they're fundamentally about who's allowed to touch interview state — exactly the engine's concern — and are now shared by `/answer` (via the engine) and the still-deprecated `/next`/`/complete` routes.

Every public method returns the same `InterviewTransitionResult` dataclass (see §4 for its shape). `EngineError` (with `NOT_FOUND` / `ALREADY_ANSWERED` codes) is the only exception type the engine raises; routes translate it to HTTP 404/409.

Internal decision methods (`_select_fallback_question`, `_create_followup`, `_select_next_question`, `_complete`) are private — callers only ever see the public three methods and the transition result contract.

**What did NOT move into the engine:** `/interview/complete` (report retrieval) stays where it was in Phase 1, deliberately — it's not a state transition, it's a read, and per your own service-boundary table that's `ReportService`'s job, not the engine's. It's flagged in §9 as the natural next piece of debt to address, not silently absorbed into the engine.

---

## 4. State transition diagram

See `docs/ARCHITECTURE.md` for the full ASCII diagram. Summary of the contract every transition returns:

```python
@dataclass
class InterviewTransitionResult:
    transition_type: TransitionType   # RETRY | FOLLOW_UP | NEXT_QUESTION | STAGE_TRANSITION | COMPLETED
    reason: str                       # human-readable explanation, also persisted
    session_id: int
    completed: bool
    score, feedback: Optional
    question_id, next_question_id, next_question_text, next_question_difficulty: Optional
    follow_up_question_id, follow_up_text, parent_question_id: Optional
    message: Optional
```

Every transition (except a rejected duplicate — see §7) writes exactly one `InterviewTransitionEvent` row via `_record_event`, capturing previous stage, new stage, transition type, reason, score, question id, and timestamp.

`STAGE_TRANSITION` is defined but not yet emitted — the only real stage change today (`intro -> completed`) is represented as `COMPLETED`, since there's no intermediate stage in the current single-stage flow. This is called out explicitly rather than faked.

---

## 5. API changes

**None, at the wire level.** `_serialize_transition()` maps every `InterviewTransitionResult` back onto the exact JSON shapes the pre-engine routes returned (verified by the fact that all 10 Phase 0/1 tests pass unmodified — those tests assert on exact response keys). `/interview/next`'s response shape is also unchanged.

Internally, `/interview/answer` and `/interview/start` no longer contain business logic — see §1.

---

## 6. Database changes

One new table, `interview_transition_events` (see `db/migrations/0002_phase2_transition_events.sql`). No existing table was altered, no existing data touched. As with the Phase 1 migration, this only matters for an existing Postgres database with data in it — a fresh database gets it automatically via `create_all()`. **Back up before running it, same as before — I still don't have access to your real database to do that myself.**

---

## 7. Tests added

`backend/tests/test_interview_engine.py` — 12 tests, calling `InterviewEngine` directly (not through HTTP), covering exactly the 12 scenarios you specified:

1. `test_strong_answer_transitions_to_next_question`
2. `test_weak_answer_transitions_to_followup`
3. `test_followup_answer_never_chains_into_second_followup`
4. `test_gibberish_answer_transitions_to_retry`
5. `test_short_but_valid_answer_is_evaluated`
6. `test_final_question_transitions_to_completed`
7. `test_repeated_submission_raises_and_does_not_duplicate`
8. `test_concurrent_submission_only_one_transition_succeeds`
9. `test_followup_answer_leads_to_next_primary_question`
10. `test_question_exhaustion_is_deterministic_completion`
11. `test_cross_user_access_denied`
12. `test_answering_after_completion_is_a_safe_noop`

Each asserts both the returned `InterviewTransitionResult` and the resulting database state, consistent with the standard set in Phase 0/1.

**A worthwhile debugging detour, documented honestly:** while writing the concurrency test (#8), I initially suspected a real race condition in the atomic-claim pattern and spent time trying to "fix" SQLite's transaction handling with a documented SQLAlchemy recipe (explicit `BEGIN` + `busy_timeout`). That change made things *worse* (introduced `database is locked` errors elsewhere) and turned out to be solving a problem that didn't exist — the actual bug was a string-matching mistake in my own test's event filter (`"Interview started."` vs. the real, longer reason string). I reverted the `database.py` change entirely once I found the real cause, and confirmed the concurrency test passes reliably across 10 consecutive runs with the original, unmodified database configuration. `db/database.py` is unchanged from Phase 0/1.

---

## 8. Full test results

```
tests/test_phase1_scenarios.py .......... (10 passed)
tests/test_interview_engine.py ............ (12 passed)
======================== 22 passed in ~7.3s ========================
```

Run 3 times consecutively with no flakiness. The concurrency test specifically (#8 above) was also run 10 times in isolation with no flakiness, after the debugging detour in §7.

---

## 9. Remaining technical debt

- **`/interview/complete` still has inline report logic**, duplicating what `services/report_service.py` (used by `/profile`'s `/report` endpoint) already does slightly differently. This wasn't folded into the engine (it's not a transition) and wasn't unified with `ReportService` either (out of this milestone's stated scope — orchestration, not report generation). This is the most obvious next piece of duplication to remove.
- **`_select_fallback_question` and `_select_next_question` are still two separate, similar implementations** of "find and create a next question" inside the engine — Phase 1 made their duplicate-avoidance behavior consistent, but this milestone didn't unify them, since doing so would touch the fixed difficulty-threshold/fallback behavior the instructions explicitly said not to change yet. Worth revisiting once `difficulty_policy.py` exists.
- **`STAGE_TRANSITION` is unused.** It's correctly modeled in the enum, but there's no real multi-stage flow yet to exercise it — that's Question Engine / interview-planner territory.
- **No idempotency key / request-id on `/interview/answer`.** The atomic-claim pattern protects against double-processing the *same question*, but a client that retries with a *new* question_id after a timeout (not knowing its first request actually succeeded) isn't protected by anything here. Not something the instructions asked for this milestone, but worth flagging.
- **`legacy_advance_deprecated` reimplements a slightly different (older, non-adaptive) question-selection path than `_select_next_question`.** This is intentional — it preserves `/next`'s original behavior exactly, per "keep existing behavior unchanged" — but it does mean the engine now contains two "pick a question" code paths for legacy-compatibility reasons. This is fine as long as `/next` stays deprecated-and-eventually-removed; it becomes debt only if `/next` is ever un-deprecated.
- **Resume upload hardening, rate limiting** — unchanged from prior phases, still open, still out of scope here.

---

## 10. Recommended next milestone

Per your restriction, I'm not proposing we jump to the full Question Engine, LLM evaluation, or any of the other named future areas. The most natural, bounded next step that builds directly on what InterviewEngine now owns is:

**`difficulty_policy.py` as its own tested module**, replacing the fixed 8/5 thresholds currently living in `InterviewEngine._next_difficulty`. This is small, self-contained, plugs into exactly one method the engine already isolates, and is explicitly named in the master documentation as its own deliverable (with the example explainable-output shape: `{"decision": "increase", "target_difficulty": "hard", "reason": "...", "evidence": [...]}`). It doesn't require touching evaluation, question selection, or follow-up logic, so it's a clean, independently-testable slice — consistent with how both this milestone and Phase 0/1 were scoped.

I have not started this. Waiting for your approval before proceeding.

---

**Update: this milestone is done.** See `docs/DIFFICULTY_POLICY.md` and `docs/PHASE3_DIFFICULTY_POLICY_REPORT.md`. `_select_fallback_question` vs. `_select_next_question` (item 9 above) remains open, as noted — DifficultyPolicy only replaced the threshold formula, not the two-path duplication.
