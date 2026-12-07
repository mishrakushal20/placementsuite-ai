# Question Engine — Phase 3: Structured QuestionBank Topic Metadata — Milestone Report

Committed on top of the accepted Question Engine Phase 2 milestone (`8ca237f`). No unrelated part of the system was touched — `QuestionSelectionPolicy`, `difficulty_policy.py`, `report_service.py`, `roadmap_service.py`, `weakness_service.py`'s `extract_topic()`, and `UserWeakArea` are all byte-for-byte unchanged.

---

## 1. Audit findings

Full detail in `docs/QUESTION_ENGINE_PHASE3_AUDIT.md`, written before any schema or code change. Highlights:

- **No production/seed data is visible from this session.** A repo-wide search found exactly one `QuestionBank`-row-creating code path in the entire repository: `tests/conftest.py`'s `seed_questions()` helper. There is no admin route, CLI, or seed file anywhere — the real question bank, wherever it lives, is populated entirely outside this codebase. This is stated as a hard constraint, not glossed over: the migration and population rule had to be designed to be safe for an *unknown* row set, not tuned against data I could inspect.
- Three independent, never-reconciled keyword classifiers already existed, all agreeing on the same three labels (`"Python"`, `"SQL"`, `"Machine Learning"`): `resolve_conservative_topic()` (`weakness_classifier.py`), `extract_topic()` (`weakness_service.py`, legacy, still uses the fabricated `"General"` default — untouched), and an inline classifier in `report_service.py`. This shared, already-agreed vocabulary became the taxonomy (see below) instead of inventing a fourth one.
- `resolve_conservative_topic()` has exactly 3 real call sites, all in `services/interview_engine.py`: one feeding `QuestionCandidate.topic` (the one this milestone changes), and two feeding `WeaknessSignal.topic`/`topic_hint` from the *answered* question's text (both out of scope — `InterviewQuestion` has no topic column and this milestone doesn't add one).
- `QuestionSelectionPolicy` and `_sufficiently_weak_topics()` both confirmed to need **zero logic changes** — both already treat topic as an opaque, already-resolved string.
- `report_service.py` and `roadmap_service.py` confirmed to have no dependency on `QuestionBank.topic` at all — neither reads it, so neither could be broken by this migration, and the audit explicitly confirmed this before deciding not to touch them (per the brief's instruction).
- `main.py` relies on `Base.metadata.create_all()`, which does not add columns to existing tables — confirming an explicit `ALTER TABLE` migration was required, not a model change alone.
- Only one test construction site for `QuestionBank` exists (`seed_questions()`), using keyword arguments — confirming the new column is purely additive and breaks no existing test by its addition alone.

---

## 2. Taxonomy chosen and rationale

**`"Python"`, `"SQL"`, `"Machine Learning"`** — exactly the three labels already shared, independently, by `resolve_conservative_topic()`, `extract_topic()`, and `report_service.py`'s inline classifier. Chosen specifically **because** it was already the de facto system-wide vocabulary, not invented fresh: this is what keeps a `preferred_topic` (derived from `WeaknessSignal.topic`, itself from `resolve_conservative_topic()`) meaningfully comparable to a structured `QuestionBank.topic` value. A fourth, independent taxonomy would have created two incompatible vocabularies and silently broken Phase 2's weakness-aware matching. The taxonomy is deliberately not expanded beyond these three in this milestone, per the brief's "intentionally small" instruction.

---

## 3. Files changed

| File | Type |
|---|---|
| `backend/db/migrations/0005_question_bank_topic.sql` | **New** — schema migration (nullable column + index) |
| `backend/db/migrations/0006_question_bank_topic_backfill.sql` | **New** — optional, separate, documented backfill for existing rows |
| `docs/QUESTION_ENGINE_PHASE3_AUDIT.md` | **New** — pre-implementation audit |
| `docs/PHASE8_QUESTION_ENGINE_PHASE3_REPORT.md` | **New** — this report |
| `backend/tests/test_question_engine_phase3.py` | **New** — 14 tests |
| `backend/db/models.py` | Modified — added `QuestionBank.topic` (nullable, indexed) |
| `backend/services/interview_engine.py` | Modified — `_eligible_question_candidates()` now reads `row.topic` directly instead of calling `resolve_conservative_topic(row.question_text)` |
| `backend/services/question_selection_policy.py` | Modified — comment/docstring only, clarifying `QuestionCandidate.topic`'s new source; zero logic changes |
| `backend/tests/conftest.py` | Modified — `seed_questions()` now accepts an optional 3rd tuple element (`topic`), defaulting to `None` exactly as before for every existing 2-tuple call |
| `backend/tests/test_question_engine_phase2.py` | Modified — 3 seeding call sites updated to pass explicit `topic="Python"` (previously implicit via keyword-matched text, which Phase 3 correctly stops doing for `QuestionBank` rows) |
| `docs/QUESTION_ENGINE.md` | Updated — new "Structured topic metadata (Phase 3)" section; "Limitations" updated |
| `docs/ARCHITECTURE.md` | Updated — "Question selection" section extended with the Phase 3 change |

**Zero changes** to `QuestionSelectionPolicy`'s actual selection logic, `difficulty_policy.py`, `report_service.py`, `roadmap_service.py`, `weakness_service.py`, `UserWeakArea`, `/interview/next`, or any API response shape.

---

## 4. Schema/migration details

`QuestionBank.topic = Column(String, nullable=True, index=True)` — added to the model. Migration `0005_question_bank_topic.sql`:

```sql
ALTER TABLE question_bank ADD COLUMN IF NOT EXISTS topic VARCHAR;
CREATE INDEX IF NOT EXISTS ix_question_bank_topic ON question_bank (topic);
```

Idempotent, additive, non-destructive — matches the exact pattern of migrations `0001`-`0004`. Not reliant on `Base.metadata.create_all()`. **Rollback:** documented in the migration file (`ALTER TABLE question_bank DROP COLUMN IF EXISTS topic;`), explicitly scoped to be run together with reverting the application-code commit, not independently. The local SQLite test database picks up the column automatically via the model definition (same mechanism as every prior milestone's tests) — the SQL migration itself is not exercised by the test suite, consistent with how `0001`-`0004` already work.

---

## 5. Existing-data migration/population results

**No existing rows were migrated or inspected, because none are visible from this session** (see audit finding #1). What was built instead, per the brief's explicit instruction ("If safe automated population cannot be established from existing data, keep existing rows NULL and provide a deterministic/admin path for future population instead"):

- **0005** leaves every row `NULL` — the correct state for data this session cannot see or vouch for.
- **0006** is an optional, separate, clearly-labeled script implementing the exact rule: a row gets a topic only if `resolve_conservative_topic()`'s identical keyword rule (same 3 keywords, same precedence) would confidently assign one; every other row stays `NULL` permanently. It guards every `UPDATE` with `WHERE topic IS NULL` (never overwrites a manually-assigned value) and includes a commented-out dry-run `SELECT` so an operator can review exactly what it would change before running it. This is the "deterministic/admin path for future population" the brief asked for, framed as a reviewable, optional SQL script rather than an application feature (since there is still no admin tool in this repo to build it into).

---

## 6. Resolver compatibility

`resolve_conservative_topic()` is **not removed, not deprecated, and not modified**. Its 3 call sites were all re-audited:
- Line ~820 (candidate topic resolution) — **changed** to read `row.topic` instead.
- Line ~697 (`topic_hint` evidence field) and line ~999 (`WeaknessSignal.topic`) — **unchanged**; both resolve the *answered* question's topic, which has nothing to do with `QuestionBank` candidate gathering and remains this function's genuine, continuing purpose.

`extract_topic()` (legacy, `weakness_service.py`) and `report_service.py`'s inline classifier are both untouched — confirmed by audit to have no dependency on `QuestionBank.topic`.

---

## 7. `QuestionSelectionPolicy` changes

**None to its selection logic.** The only change touching this file is a docstring/comment update to `QuestionCandidate.topic`'s field comment, clarifying its new source. `select()` itself — exclusion, topic-match attempt, deterministic fallback, tie-breaking — is byte-for-byte unchanged from Phase 2, and still has no DB access, no LLM, no randomness, exactly as required. Verified by the full, unmodified 16-test `test_question_selection_policy.py` suite continuing to pass.

---

## 8. Weakness-aware selection changes

**None to the wiring itself** (`_select_next_question`'s `preferred_topic` computation from Phase 2 is untouched). What changed is what `preferred_topic` is compared *against*: previously `QuestionCandidate.topic` from keyword-matched text, now from the structured column. The comparison itself (`candidate.topic == context.preferred_topic`) was already, and remains, an exact string match — never fuzzy, never substring, never embedding-based, satisfying the brief's explicit requirement. `test_weakness_aware_selection_uses_structured_topic` and `test_weakness_aware_selection_falls_back_when_no_structured_topic_matches` verify this end-to-end through `InterviewEngine`.

---

## 9. Tests added + total

**14 new tests** (`backend/tests/test_question_engine_phase3.py`):
1. `test_question_bank_topic_can_be_null`
2. `test_existing_rows_without_topic_remain_valid`
3. `test_structured_topic_is_authoritative_over_question_text`
4. `test_null_structured_topic_is_never_backfilled_from_question_text`
5. `test_no_general_fallback_for_unclassified_rows`
6. `test_preferred_topic_matches_exact_structured_topic`
7. `test_mismatched_structured_topics_never_fuzzy_match`
8. `test_old_resolver_cannot_override_explicit_structured_topic`
9. `test_weakness_aware_selection_uses_structured_topic`
10. `test_weakness_aware_selection_falls_back_when_no_structured_topic_matches`
11. `test_structured_topic_selection_is_deterministic`
12. `test_already_asked_exclusion_still_works_with_structured_topics`
13. `test_difficulty_filtering_still_enforced_with_structured_topics`
14. `test_structured_topic_preference_cross_user_isolation`

All 15 of the brief's listed scenarios are covered (scenario 15, "existing suite remains green", is the full-suite run below). 5 existing Phase 2 tests needed small, expected updates (passing explicit `topic="Python"` to `seed_questions()` instead of relying on text containing "python") since Phase 3 correctly stops deriving `QuestionBank` candidate topics from text — this was anticipated in the audit, not a regression.

**Total: 129 tests passed** (115 from prior milestones + 14 new), run 3 consecutive times with zero flakiness.

---

## 10. Limitations

- No real `QuestionBank` data was available to migrate or validate against in this session — the migration and backfill scripts are written to be safe for an unknown row set, not verified against actual production rows. This should be confirmed against the real database (with a backup taken first) before `0006` is ever run there.
- The taxonomy is still only 3 labels — most real-world questions will have `topic=NULL` unless explicitly assigned (by `0006` or a human), which is honest but limited coverage, not "complete topic intelligence."
- `WeaknessSignal.topic` (the other side of a weakness-aware match) still comes from keyword-matching the *answered* question's text via the unmodified `resolve_conservative_topic()` — `InterviewQuestion` did not get a structured topic column in this milestone. Both sides share the same taxonomy, but one side is structured and the other remains keyword-derived.
- There is still no admin/seed tool in this repository to assign or manage `QuestionBank.topic` through the application — population remains either the optional SQL backfill or direct, external database access.
- Per the explicit scope boundary, no multi-topic weighted preference, LLM classification, or semantic embeddings were implemented — this milestone is purely about the structured field and its authority over selection, nothing more.

---

## 11. Recommended next milestone

Proposed, not started. Given a structured, authoritative (if still sparse) `QuestionBank.topic`, two reasonable directions:

**(a) Multi-topic weighted preference** — the Phase 2 report's own deferred idea: if a user has 2+ simultaneously-qualifying weak topics, rank them (e.g. by weak-answer count) instead of always taking the first alphabetically. Now sits on top of a cleaner topic source.

**(b) An admin/seed path for `QuestionBank.topic`** — a small, explicit tool (CLI or a narrowly-scoped admin route) to assign/correct topics on existing rows, closing the gap the audit found (no in-app way to manage this data today) without resorting to direct database edits or the optional SQL backfill every time.

Waiting for your direction before starting either or anything else.
