# Phase 0 + Phase 1 Report — Security Baseline & Interview Stabilization

Baseline was preserved before any change: a local git repository was initialized on the exact uploaded code and tagged `baseline-pre-phase0` before anything was touched, so every change below is diffable against the untouched original. That baseline is not included in the delivered zip (see "Security changes" for why), but the diff summary here is generated from it.

---

## 1. Files changed

| File | Type |
|---|---|
| `backend/core/config.py` | **New** — centralized env-based configuration |
| `backend/.env.example` | **New** — placeholder config template |
| `backend/requirements.txt` | **New** — no dependency manifest existed before |
| `backend/db/migrations/0001_phase1_followup_columns.sql` | **New** — manual migration for the two new columns |
| `backend/tests/conftest.py` | **New** — test fixtures |
| `backend/tests/test_phase1_scenarios.py` | **New** — scenario-matrix test suite |
| `backend/core/auth.py` | Modified — JWT secret/algorithm now from config |
| `backend/db/database.py` | Modified — DB URL from config, sqlite-safe connect args |
| `backend/db/models.py` | Modified — added `parent_question_id`, `is_followup` |
| `backend/main.py` | Modified — CORS allow-list from config instead of wildcard |
| `backend/routes/interview_routes.py` | Modified — see §2 |
| `frontend/src/App.js` | Modified — removed hardcoded token, added login gate, fixed follow-up ID tracking |

12 files touched, 0 deleted. `docs/CURRENT_STATE_AUDIT.md` (from the prior turn) is carried into the delivered repo under `docs/`.

---

## 2. Exact changes made

**Phase 0 — security/config**
- `db/database.py`: hardcoded Postgres URL replaced with `core.config.DATABASE_URL` (env-sourced). SQLite gets `check_same_thread: False`; Postgres is unaffected.
- `core/auth.py`: hardcoded `SECRET_KEY`/`ALGORITHM` replaced with `core.config.JWT_SECRET_KEY`/`JWT_ALGORITHM` (env-sourced).
- `main.py`: CORS `allow_origins=["*"]` replaced with an explicit allow-list read from `ALLOWED_ORIGINS`; app now fails fast at startup if that list is empty, rather than silently defaulting to something unsafe.
- `core/config.py` (new): reads all of the above via `python-dotenv` + `os.environ`, and raises a clear error at startup if a required secret is missing — no silent insecure fallback.
- `backend/.env.example` (new): placeholders only, no real values.
- `backend/.gitignore`: already correctly ignored `.env` before this work — verified, not changed.
- `backend/requirements.txt` (new): none existed before. Includes `bcrypt==4.0.1` pinned explicitly — the unpinned `passlib[bcrypt]` combination pulls a `bcrypt` release that breaks passlib's internal version probe (`AttributeError: module 'bcrypt' has no attribute '__about__'`) and then fails outright on its self-test (`ValueError: password cannot be longer than 72 bytes`), which made **every** register/login call fail in a clean environment. This is a pre-existing, unrelated-to-Phase-0/1 dependency problem uncovered while setting up a reproducible install — fixed because nothing else could be tested without it.
- `requirements.txt` also adds `python-multipart` (required by FastAPI for the existing `resume_routes.py` upload endpoint — this was already a runtime requirement of the existing code, just never captured anywhere) and `python-dotenv`.
- Frontend: hardcoded long-lived bearer token deleted from `App.js`. A minimal email/password login form now calls the existing `/login` endpoint and holds the token only in React state (memory), never in source or persistent browser storage. The API base URL is now `process.env.REACT_APP_API_BASE_URL`-configurable instead of a second hardcoded `localhost` string.

**Phase 1 — interview stabilization** (all in `routes/interview_routes.py` unless noted)
- Fixed the `top_topic` `NameError`: the commented-out assignment is restored, and weak-topic routing is gated behind `core.config.ENABLE_WEAK_TOPIC_ROUTING` (defaults to `false`), per item 2's determinism requirement. The flag exists so this can be turned back on later without another code change, once it's a tested policy rather than a random 1-in-3 branch.
- The same flag disables the equivalent 1-in-3 random weak-topic branch inside `/answer`, and `/next`'s `topic = session.context` (which was reading the wrong field regardless) is now `topic = None`.
- **Ownership checks** added via two helpers, `_get_owned_session` and `_get_owned_question`, used by `/answer`, `/next`, and `/complete`. Both return a plain 404 whether the resource doesn't exist or belongs to another user — the response never distinguishes the two, so an attacker can't use it to enumerate valid IDs.
- **`order_number`** now set explicitly (`= 1`) when `/start` creates the first question; every other creation path already set it correctly, so this was the only gap.
- **Duplicate/concurrent-answer protection**: `/answer` now claims a question with a single atomic conditional update — `UPDATE interview_questions SET answer_text = ... WHERE id = ... AND answer_text IS NULL` — before doing anything else. This is safe on both SQLite and Postgres (see comment in code) without relying on database-specific row locks, and is what makes both the "repeated answer" and "concurrent submissions" scenarios deterministic.
- **Follow-up as a real child record**: a follow-up is now persisted as its own `InterviewQuestion` row with `parent_question_id` pointing at the primary question and `is_followup=True`, instead of being answerable only by resubmitting the parent's `question_id` (which used to silently overwrite the parent's stored answer/score). The response now includes `follow_up_question_id`. The frontend was updated to submit the follow-up's answer against that new ID.
- **Max one follow-up per primary question** (the documented V1 rule) is enforced by skipping follow-up generation entirely when the question being answered is itself already a follow-up (`if not question.is_followup: followup = generate_followup(...)`).
- **`/interview/next`** is kept (not deleted — see §8), but is now ownership-checked, deterministic (topic forced to `None`), and logs a deprecation warning on every call.
- **Two related correctness bugs fixed** because they were directly in the required test scenarios' path: (a) `/answer`'s "too many failures" fallback question search didn't exclude already-asked questions, so it could hand back a duplicate primary question — now filtered the same way the main path is; (b) two places returned `"completed": true` in the HTTP response without ever setting `session.status = "completed"` in the database, so a client trusting only the response, or a later `/interview/complete` call, would see an inconsistent state — both now update the DB before returning.
- **`/interview/complete`**: previously computed the average by dividing by *all* questions (`q.score or 0`), and the strong/weak split would crash with `TypeError` on any question that was asked but never scored (`None >= 7`). Now filters to scored questions only for both the average and the split, per the documentation's "average uses scored responses only" policy.

**Not changed in Phase 1** (explicitly out of scope per your instructions): the fixed `8/5` difficulty thresholds, `evaluation_service.py`'s scoring formula, and `followup_service.py`'s keyword-table logic are untouched — these are Phase 2+ (difficulty policy / evaluation engine) work, not stabilization.

---

## 3. Tests added

`backend/tests/test_phase1_scenarios.py`, 10 tests, one per required scenario:

1. `test_strong_answer_scores_high_and_advances_session`
2. `test_weak_answer_scores_low_and_logs_weakness`
3. `test_gibberish_answer_is_rejected_without_scoring`
4. `test_short_but_valid_answer_is_scored_not_rejected`
5. `test_repeated_answer_is_rejected_and_does_not_corrupt_state`
6. `test_no_duplicate_primary_question_before_exhaustion`
7. `test_question_pool_exhaustion_marks_session_completed`
8. `test_cross_user_cannot_access_or_answer_another_users_question`
9. `test_concurrent_duplicate_submissions_only_one_succeeds` (uses a `threading.Barrier` to fire two real concurrent HTTP requests at the same question)
10. `test_followup_is_persisted_as_child_of_parent_question` (also verifies the max-one-follow-up rule)

Every test asserts **both** the HTTP response and the resulting database state, re-read fresh from the DB after the call — not just status codes. `backend/tests/conftest.py` provides the fixtures: an isolated SQLite database that's dropped and recreated before every test (so ordering can't leak state), and a deterministic stand-in for `services.ai_service.get_similarity_score` (word-overlap ratio instead of a real embedding model — see §7 for why, this only affects the test process).

**Note on test-only infrastructure vs. production:** the app itself is unchanged in how it uses `evaluate_answer`/`get_similarity_score`; only the test process substitutes a fake implementation so the suite doesn't need network access to download a real embedding model. Production behavior is unaffected.

---

## 4. Test results

```
10 passed in 7.16s
```

All 10 scenario tests pass. I also independently verified the full FastAPI app boots correctly with the real `.env`-driven config (all 11 routes registered, CORS middleware configured with the correct allow-list) — see §7 for the one thing I could *not* fully verify in this environment.

---

## 5. Database changes

Two new nullable columns on `interview_questions`:
- `parent_question_id INTEGER REFERENCES interview_questions(id)`
- `is_followup BOOLEAN NOT NULL DEFAULT FALSE`

For a **fresh** database (SQLite or Postgres), these are created automatically — the app still calls `Base.metadata.create_all()` on startup, which creates missing tables/columns for a database that doesn't have them yet.

For an **existing** Postgres database with data already in it, `create_all()` will *not* add columns to an existing table. A manual migration script is provided: `backend/db/migrations/0001_phase1_followup_columns.sql`. Per your instruction (Phase 0, item 9), **do not run it without first taking a full backup/checkpoint of the real database** — I don't have access to your actual database from this environment, so I could not take that backup or run the migration myself. The script only adds nullable columns and touches no existing rows, but the backup should happen regardless, before any schema change.

No other schema changes were made. No existing data model was altered or removed.

---

## 6. Security changes

- Hardcoded Postgres credential, hardcoded JWT secret, and hardcoded frontend bearer token are all removed from source and now come from environment variables (`.env`, git-ignored, `.env.example` provided as a placeholder template).
- **I did not print, log, or otherwise expose any newly generated secret anywhere in this conversation** — a local dev `.env` was generated directly to disk with `chmod 600` for my own testing, without ever echoing its contents.
- **You still need to do the following yourself, since I have no access to your real infrastructure:**
  - Rotate the actual Postgres password on your real database server, and put the new value in your own `.env` (never commit it).
  - The exposed JWT secret was already in your uploaded source — if it was ever pushed to a shared/public git remote, treat it as compromised: generate a new one (e.g. `python -c "import secrets; print(secrets.token_hex(32))"`) and put it in your `.env`. Rotating it immediately invalidates every previously issued login token, which is expected.
  - **Git history**: the zip you gave me has no `.git` directory, so there was no history for me to clean — I created a fresh local repo purely to diff my own changes against the original, and that local repo (with its baseline commit containing the old secrets) is **not** included in what I'm handing back to you, specifically so it doesn't reintroduce the exposed values anywhere. If your *actual* GitHub/GitLab repository's history contains these secrets, that history needs separate cleanup on your end (`git filter-repo` or BFG Repo-Cleaner) — I can walk you through that if you confirm where the real repo lives, but I can't do it from a zip snapshot with no history in it.
- CORS: wildcard + credentials replaced with an explicit origin allow-list (`ALLOWED_ORIGINS` env var), which is both the spec-correct fix and closes the "any site can make credentialed requests" exposure.
- Cross-user access to interview sessions/questions is now blocked (ownership checks on `/answer`, `/next`, `/complete`), verified by an automated test that actually attempts the attack.
- Resume upload validation (size limits, content sniffing beyond client-supplied `content_type`) was **not** addressed — out of scope for Phase 0/1 as you defined it, but flagged in the audit and repeated below as a remaining risk.

---

## 7. Remaining risks

- **Sentence-transformers model loading requires network access to huggingface.co**, which this sandbox doesn't have — I could not fully boot the real `services/ai_service.py` end-to-end here (verified via a stand-in instead; see §4). This isn't a defect introduced by this work, but you should do one real end-to-end boot + manual smoke test in your own environment (with real network access) before considering Phase 0/1 fully verified in production.
- **Resume upload hardening is still open**: no size limit, no content-sniffing beyond the client-supplied `content_type` header, no malware/content scanning (flagged in the audit, not addressed here — out of Phase 0/1 scope as specified).
- **The "too many failures" fallback path and the main next-question path are still two separate, similar-but-not-identical code paths** inside `/answer`. I made their duplicate-avoidance behavior consistent, but they remain two implementations of "pick a next question" rather than one — this is exactly the kind of duplication `InterviewEngine` should absorb in Phase 2, not something worth partially unifying now.
- **No rate limiting** anywhere (login, answer submission, resume upload) — unchanged from the audit, out of scope here.
- **`GET /interview/complete` is not idempotent-safe against being called mid-interview** — it will happily mark an in-progress session `"completed"` and compute a partial report if called early. This existed before Phase 1 and wasn't part of the required scenario matrix, so I left it, but it's worth deciding intentionally in Phase 2 (should completing early be allowed, blocked, or produce a different report shape?).
- **The atomic "claim" pattern protects the answer-write race, but not double *processing* of side effects that read stale data mid-request** (e.g., two truly simultaneous requests reading `session.failure_count` before either writes it back). The concurrency test only exercises the same-question race, which is the scenario you specified; a broader concurrency audit of `InterviewSession` field updates is reasonable Phase 2 scope.
- **Migration script is not yet run against a real database** — see §5. This needs your action, with a backup first.

---

## 8. Does `/interview/next` have any remaining callers?

**No.** I grepped the entire repository — both backend (`routes/`, `services/`) and frontend (`frontend/src/App.js`, the only frontend source file that makes API calls) — for any reference to `/interview/next` or `"/next"`. The only occurrences are the endpoint's own definition, its docstring, and its deprecation log line. The frontend only ever calls `/interview/start` and `/interview/answer`. It is safe to remove `/interview/next` once you're comfortable no external client (mobile app, Postman collection, another service) depends on it either — that's a judgment call about consumers outside this codebase that I can't verify from here.

---

## 9. Proposed design for `services/interview_engine.py` (next phase — not built yet)

This is a proposal only, per your instruction not to build it in this phase.

**Responsibility.** `InterviewEngine` becomes the *only* thing that mutates `InterviewSession`/`InterviewQuestion` state. Routes stop containing business logic; they become thin: parse request → call one `InterviewEngine` method → return its result.

**Shape:**
```python
class InterviewEngine:
    def __init__(self, db: Session):
        self.db = db

    def start(self, user: User, role: str, company: str, difficulty: str) -> InterviewTransitionResult: ...
    def submit_answer(self, user: User, question_id: int, answer_text: str) -> InterviewTransitionResult: ...
    def complete(self, user: User, session_id: int) -> InterviewReport: ...
```

`InterviewTransitionResult` is a plain dataclass/Pydantic model — not a raw dict like today's routes return — so the engine's output is typed and testable independent of FastAPI.

**Migration strategy (incremental, matching your "re-engineer incrementally with tests" rule):**
1. Move the ownership-check helpers (`_get_owned_session`, `_get_owned_question`) into the engine unchanged first — they're already pure and tested.
2. Move the atomic-claim logic next — it's the one piece of genuinely tricky, already-tested behavior, so moving it first with the existing tests as a safety net de-risks everything after it.
3. Move gibberish/meaningless-answer handling, then evaluation, then follow-up, then next-question-selection, then completion — each as its own commit, re-running the existing 10 scenario tests after every single move before proceeding to the next.
4. Only once all logic has moved and all 10 tests still pass unmodified do the route handlers get slimmed down to call `InterviewEngine` methods.
5. `difficulty_policy.py`, a real evaluation engine, and the question engine rework are separate, later changes that plug into the engine's decision points — the engine's job in this phase is to *own the transitions*, not to redesign what happens inside each one. That keeps this phase's diff reviewable and keeps every intermediate commit green.

I have not created this file or moved any logic into it. Phase 0 and Phase 1 stop here, as instructed — let me know when you want to proceed to the `InterviewEngine` migration.
