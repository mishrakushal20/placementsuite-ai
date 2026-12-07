# Question Engine — Audit (pre-milestone)

Inspected before writing any new code, per the milestone brief.

## Current selection flow

**`services/question_service.py`** has two functions — `generate_question` and `get_next_question` — that are **byte-for-byte identical in logic**: query `QuestionBank` where `role ILIKE %role%` and `difficulty == difficulty` (exact match), optionally `question_text ILIKE %topic%` when a topic is passed, exclude any question whose text is already in the caller's `asked_questions` list, then `random.choice()` over whatever remains. This is pure duplication, not two different strategies — a prime candidate for consolidation, but out of scope to merge here (see "Compatibility constraints" below; both functions still have live, if different, callers).

**Call sites in `InterviewEngine`:**

| Call site | Function used | Difficulty | Topic | Notes |
|---|---|---|---|---|
| `start()`, weak-topic branch | `generate_question` | `"medium"` (hardcoded) | `top_topic` | Only runs if `ENABLE_WEAK_TOPIC_ROUTING=true` (disabled by default since Phase 1) |
| `start()`, resume branch | *(none — `generate_resume_questions`)* | n/a | n/a | Untouched, out of scope |
| `start()`, default branch | `generate_question` | caller-supplied (`InterviewStart.difficulty`, default `"easy"`) | none | **This is the one this milestone changes.** |
| `_select_next_question` (main adaptive path) | `get_next_question` | `DifficultyPolicy`'s `target_difficulty` | `top_topic` if `ENABLE_WEAK_TOPIC_ROUTING` else `None` | **This is the other one this milestone changes.** |
| `_select_fallback_question` (3-consecutive-failures escape hatch) | *(inline query, not question_service)* | none — filters by role only | none | Deliberately difficulty-agnostic since Phase 0/1; left untouched |
| `legacy_advance_deprecated` (`/interview/next`) | `generate_question` | `"easy"` (hardcoded) | `None` | Deprecated, zero known callers (confirmed in the InterviewEngine milestone); left untouched |

**`_create_followup`** does not call either question-selection function at all — follow-ups are synthesized text from `FollowupService`, never drawn from `QuestionBank`. Structurally, a follow-up can never compete with primary selection, because `QuestionBank` has no concept of follow-ups at all.

## QuestionBank model

```python
class QuestionBank(Base):
    id, role, difficulty, question_text, expected_keywords
```

**No `topic` or `category` column** — confirmed identical to the finding in the Weakness Tracking audit. Any "topic" used in selection today comes from `ILIKE` text search against `question_text` itself (weak-topic routing) or from `weakness_service.extract_topic()` / the new `weakness_classifier.resolve_conservative_topic()`, both of which classify by keyword-matching the question text, not by reading structured metadata.

## InterviewQuestion ordering semantics

`order_number` is set to `session.current_question + 1` at creation (or `1` for the very first question in `start()`), and `session.current_question` is incremented in lockstep by the same code that creates the row. `asked_questions` (a `"|||"`-joined string of question *texts*, not IDs) is InterviewEngine's own exclusion list — this is what both `generate_question`/`get_next_question` receive as `asked_questions`. This milestone does not change either of these mechanisms.

## Follow-up question handling

Already fully separated from primary selection (see table above) — `is_followup` and `parent_question_id` on `InterviewQuestion` exist specifically so a follow-up is never confused with a primary question. This milestone does not touch `_create_followup` or `FollowupService` at all.

## DifficultyPolicy integration (current)

`_select_next_question` already calls `self._difficulty_policy.decide(signals)` and passes `decision.target_difficulty.value` straight into `get_next_question(difficulty=...)`. This is exactly the relationship the target architecture describes (`DifficultyPolicy → QuestionSelectionPolicy`) — it already exists as a plain function call; this milestone's job is to make what's on the *receiving* end of that call (the selection itself) deterministic and structured, not to change `DifficultyPolicy` or how it's invoked. `difficulty_policy.py` is not modified in this milestone (confirmed: zero lines touched).

## `/interview/next` compatibility

Already deprecated (InterviewEngine milestone), already delegates to `InterviewEngine.legacy_advance_deprecated`, already has zero known callers (reconfirmed by grep — no change since the last audit). Left completely untouched by this milestone; it still uses `generate_question` with hardcoded `"easy"` difficulty exactly as before.

## What can be reused

- The existing `asked_questions`-text-exclusion mechanism (`InterviewEngine._asked_questions`) — reused as-is by the new policy's context.
- `weakness_classifier.resolve_conservative_topic()` — reused as-is to resolve a question's topic conservatively (returns `None` instead of a fabricated `"General"` bucket), rather than writing a third topic classifier.
- The existing `QuestionBank` role/difficulty query shape (`role.ilike(...)`, `difficulty == ...`) — reused for candidate gathering, so eligibility semantics don't silently change.

## What is duplicated (documented, not fixed here)

`generate_question` and `get_next_question` remain two names for one function. Not consolidated in this milestone because both still have live legacy callers (`start()`'s weak-topic/resume-adjacent paths, and the deprecated `/next` path) that this milestone was explicitly told not to touch or redesign — merging them would mean touching those call sites too, which is out of scope ("no unrelated changes", "do not perform a broad rewrite").

## What is unsafe/legacy (left as-is, documented)

- `random.choice` in both `question_service.py` functions and in `_select_fallback_question` — replaced only at the two call sites this milestone targets (`start()`'s default branch, `_select_next_question`). The failure-fallback escape hatch and the deprecated `/next` path keep their existing random behavior; changing them wasn't requested and both are edge/legacy paths with narrower blast radius.
- Weak-topic routing (`ENABLE_WEAK_TOPIC_ROUTING`) is unrelated to this milestone and remains disabled by default, untouched.

## Compatibility constraints going into this milestone

- `/interview/start` and `/interview/answer`'s JSON response shapes must not change.
- `/interview/next` must keep working exactly as it does today.
- `QuestionBank` schema must not change.
- `UserWeakArea` must not change.
- The new policy must be additive at the two call sites it replaces — same inputs available today (role, difficulty, asked-question texts), same "no eligible candidates → treat as exhausted" contract InterviewEngine already handles.
