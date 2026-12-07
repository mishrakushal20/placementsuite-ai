# Question Engine — Phase 4 Audit (pre-implementation)

Inspected before any schema or code change, per the milestone brief.

## Current `QuestionBank` schema

```python
class QuestionBank(Base):
    __tablename__ = "question_bank"
    id = Column(Integer, primary_key=True, index=True)
    role = Column(String, index=True)
    difficulty = Column(String)          # DB-level: no CHECK constraint
    question_text = Column(Text, nullable=False)
    expected_keywords = Column(Text)     # nullable
    topic = Column(String, nullable=True, index=True)   # added Phase 3
```

No unique constraint, no composite index, no CHECK constraint on `difficulty`, anywhere. All "validation" that exists today is purely conventional (every seeded row happens to use sane values) — nothing in the schema or any code path actually enforces it.

## Fields: required vs. optional

| Field | DB-level | Actually required in practice |
|---|---|---|
| `role` | nullable (no `nullable=False`) | Functionally required — `role.ilike(f"%{role}%")` against `None`/empty would match nothing meaningfully; every real call site supplies a role string. |
| `difficulty` | nullable | Functionally required — candidate gathering filters by exact `difficulty ==` match; a row with `difficulty=None` could never be selected by any current code path (dead data, not an error, but pointless). |
| `question_text` | `nullable=False` (DB-enforced) | DB prevents `NULL`, but **does not** prevent `""` or whitespace-only text — nothing rejects that today. |
| `expected_keywords` | nullable | Genuinely optional. `evaluation_strategies.py`'s `evaluate()` already guards `if not expected_keywords: expected_keywords = ""` before splitting — confirmed safe with `None`. |
| `topic` | nullable (Phase 3) | Genuinely optional by design — `NULL` is permanent, valid, meaningful ("no confidently-known topic"), not a gap. |

## Every `QuestionBank` creation/update path (full inventory)

A repo-wide search (`grep -rn "QuestionBank" --include=*.py .`) confirms, unchanged since the Phase 3 audit: **every reference to `QuestionBank` outside `db/models.py` and tests is a read** (`.query()`, `.filter()`, `.get()`). There is still exactly one place in the whole repository that ever constructs a `QuestionBank` row: `tests/conftest.py`'s `seed_questions()`. No admin route, no CLI, no import script, no production write path exists. This milestone's import/seed mechanism will be the first non-test write path this codebase has ever had.

## Difficulty representation

`services/difficulty_policy.py` already defines the authoritative vocabulary used everywhere else in the system:

```python
class DifficultyLevel(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"
    # EXPERT reserved, never emitted by V1's policy or used by any QuestionBank row today
```

This is reused as-is for authoring validation (see "Authoring contract" below) rather than inventing a second difficulty vocabulary. No new difficulty level is introduced, and `difficulty_policy.py` is not modified.

## Role representation

**No controlled vocabulary exists anywhere** for `role` — confirmed by grepping `routes/`, `services/`, and `db/` for any role enum, constant list, or validation. `InterviewStart.role` (the API request schema) is a bare `str`. `QuestionBank.role` is matched via `role.ilike(f"%{role}%")` — a substring match, not an exact/enum match. "Existing semantics" for `role` are therefore: an arbitrary, non-empty, free-text string. The authoring contract reflects this honestly — it validates non-emptiness, not membership in some list that doesn't exist today. Inventing a role taxonomy here would be scope creep beyond what the brief asked for ("role must follow existing semantics").

## Topic representation

Centralized **nowhere** today, despite three independent classifiers agreeing on the same three labels:

| Where | What it does with `"Python"`/`"SQL"`/`"Machine Learning"` |
|---|---|
| `services/weakness_classifier.py`'s `resolve_conservative_topic()` | Returns one of these 3 literals, or `None` |
| `services/weakness_service.py`'s `extract_topic()` (legacy) | Returns one of these 3 literals, or the fabricated `"General"` (pre-existing, documented, untouched) |
| `services/report_service.py`'s inline classifier | Same 3 literals, or its own `"General"` fallback (pre-existing, documented, untouched — see below) |

This milestone centralizes the taxonomy into one module and repoints `resolve_conservative_topic()` at it (behavior-preserving — same inputs produce the same outputs). **`report_service.py` and `roadmap_service.py` are deliberately left untouched**, per the brief's own instruction ("Do not modify report_service.py or roadmap_service.py unless the audit proves a direct break") — this audit proves no break (see "Compatibility" in the Phase 3 audit, reconfirmed here: neither reads `QuestionBank.topic`), and `report_service.py`'s classifier has been independently documented as a separate, pre-existing, unreconciled piece of legacy code since the Weakness Tracking milestone. Centralizing its literals too would be an unrelated, unrequested rewrite of code this milestone has no reason to touch.

## `expected_keywords` representation

A plain comma-separated string, parsed at evaluation time (`services/evaluation_strategies.py`): `[k.strip().lower() for k in expected_keywords.split(",") if k.strip()]`. This confirms the real structural expectation: if provided, it should be a string containing at least one non-empty, comma-delimited token after stripping — a value like `","` or `"   "` is technically a non-null string today but produces zero usable keywords, which is indistinguishable from "no keywords" to the evaluator but is a sign of a malformed authoring input worth rejecting explicitly rather than silently accepting.

## Duplicate-question handling

**No duplicate detection exists anywhere today** — no unique constraint, no application-level check. A repo-wide scan of every existing `seed_questions()` call across the test suite found zero cases of the same `(role, difficulty, question_text)` triple being seeded twice within a single test (each test gets a fresh, empty table via the `fresh_database` autouse fixture). There **is** an existing, deliberate pattern — used in `test_question_engine_phase2.py` — of seeding the *same question text* across *different* difficulty tiers within one test (e.g. `"What is a SQL JOIN?"` seeded at `"easy"`, `"medium"`, and `"hard"` in the same test function). This is not a same-pool duplicate: `_eligible_question_candidates()` always filters by an exact `difficulty ==` match, so these rows never compete with each other for selection. **Conclusion: the only duplicate that actually matters — one that could confuse selection or asked-text exclusion — is an exact `(role, difficulty, question_text)` match.** That is the scope this milestone's duplicate check uses; it does not flag identical text across different difficulty tiers, which is an existing, legitimate authoring pattern this milestone must not break.

## Existing migrations

`0001`-`0006` reviewed; none touch `question_bank` except `0005`/`0006` (the Phase 3 topic column + optional backfill). No migration adds a unique constraint or any other constraint to `question_bank`. This milestone adds no new migration — see "Migration/data safety" in the completion report for why.

## What a future admin/import workflow would need (not built here)

Noted for the record, not implemented (explicitly out of scope — "Do NOT build a web admin UI yet"):
- An authenticated HTTP surface to submit individual items (today: none; `routes/` has no `QuestionBank`-writing route at all, so adding one was audited and found **not** "already architecturally expected" — there is no precedent for it, so per the brief's instruction this milestone does not add one).
- A way to list/search existing `QuestionBank` rows by role/difficulty/topic for an operator reviewing a would-be import.
- A way to edit or retire (not delete) an existing row.
These are reasonable future scope, not this milestone's.
