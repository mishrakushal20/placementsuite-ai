# Question Engine — Phase 4: QuestionBank Authoring & Validation Foundation — Milestone Report

Committed on top of the accepted Question Engine Phase 3 milestone (`83f7ef3`). No unrelated part of the system was touched — `QuestionSelectionPolicy`, `InterviewEngine`'s state-transition logic, `DifficultyPolicy`, `report_service.py`, `roadmap_service.py`, `weakness_service.py`'s `extract_topic()`, and `UserWeakArea` are all byte-for-byte unchanged. **This milestone does not add an admin console, an HTTP endpoint, or any LLM-assisted generation** — it is a backend validation/import utility only.

---

## 1. Audit findings

Full detail in `docs/QUESTION_ENGINE_PHASE4_AUDIT.md`, written before any schema or code change. Highlights:

- A repo-wide search confirmed `tests/conftest.py`'s `seed_questions()` is the **only** `QuestionBank`-row-creating code path anywhere in the repository — no admin route, no CLI, no seed file, no production write path exists. This confirmed an HTTP/admin endpoint would be new scope, not something "already architecturally expected" — so none was built, per the brief's explicit condition.
- Current `QuestionBank` schema documented field-by-field: which columns are DB-nullable vs. functionally required in practice (`question_text`, `role`, `difficulty` are always populated by every existing creation call; `expected_keywords` and `topic` are genuinely optional).
- `DifficultyLevel` (`services/difficulty_policy.py`) already exists as the authoritative difficulty vocabulary used by selection — reused directly for authoring validation rather than restated as a second, independent list. `EXPERT` is a real enum member but is never emitted by `DifficultyPolicy` V1 and no existing row uses it — excluded from what authoring currently accepts, so authoring cannot get ahead of what selection can ever choose.
- No role taxonomy or enum exists anywhere in the codebase — role is free text, matched with `ilike` at selection time. This milestone does not invent one; validation only rejects empty/whitespace role.
- All three pre-existing, independently-agreeing topic classifiers were re-confirmed (`resolve_conservative_topic()`, `weakness_service.extract_topic()`'s `"General"`-fallback legacy classifier, and `report_service.py`'s inline classifier) — only the first was in scope for this milestone's concerns (authoring validation + `QuestionCandidate` topic resolution); the other two remain untouched, documented, pre-existing technical debt.
- `expected_keywords`' real structural contract confirmed: comma-separated string, parsed via `.split(",")`, already null-safe at evaluation time — validation here only guards against a value with zero usable tokens (not `None`, which stays valid).
- Duplicate-handling audit: no DB constraint or application check exists anywhere. The one legitimate existing pattern found was identical question text reused across *different* difficulty tiers within the same test (e.g. the same Python question appearing at both `easy` and `medium`) — confirmed this is not a same-pool duplicate, since selection always filters by an exact role+difficulty match first. This directly shaped the duplicate-detection scope (see below).
- No existing migration adds any `question_bank` constraint — confirmed before deciding no migration was needed for this milestone either.

---

## 2. Authoring contract

`QuestionBankItem` (`backend/services/question_bank_authoring.py`) — a plain dataclass mirroring the actual existing `QuestionBank` schema exactly:

```python
@dataclass
class QuestionBankItem:
    question_text: str
    role: str
    difficulty: str
    expected_keywords: Optional[str] = None
    topic: Optional[str] = None
```

No field is invented beyond what `db/models.py`'s `QuestionBank` already has; no existing column is left out.

---

## 3. Validation rules

`validate_question_bank_item(item) -> ValidationResult` — explicit, non-coercive, every rule traceable to the audit:

- `question_text`: rejected if `None`, empty, or whitespace-only.
- `role`: rejected if `None`, empty, or whitespace-only; otherwise free text, matching the system's existing lack of a role taxonomy.
- `difficulty`: must be a member of `SUPPORTED_DIFFICULTIES` (`DifficultyLevel`'s real values, excluding `EXPERT`). Unsupported values are rejected outright — **never** silently converted, lowercased, or defaulted.
- `topic`: `None` is always valid ("unknown"). A non-`None` value must be an exact member of the centralized taxonomy — unsupported values are rejected, **never** silently mapped to the closest match or to `"General"`.
- `expected_keywords`: `None` stays valid. A provided value must contain at least one non-empty, comma-separated token — a bare comma or whitespace-only value is rejected rather than silently treated as "no keywords."

`ValidationResult` reports every violation found on an item, not just the first.

---

## 4. Centralized taxonomy

`backend/services/topic_taxonomy.py` — the single new authoritative source:

```python
SUPPORTED_TOPICS = frozenset({"Python", "SQL", "Machine Learning"})
```

These are the exact same three labels Phase 3's `resolve_conservative_topic()` already produced — the taxonomy does not add or remove a topic, it gives the existing, already-agreed vocabulary one canonical home. `resolve_conservative_topic()` (`weakness_classifier.py`) now imports its string constants from this module instead of restating them as literals; its precedence (python → sql → "machine learning" → `None`) and behavior are unchanged, confirmed by the existing Phase-3 test suite continuing to pass unmodified.

**Deliberately not touched:** `weakness_service.extract_topic()` (legacy `"General"` fallback for `UserWeakArea`) and `report_service.py`'s inline classifier — both pre-existing, independently documented, and explicitly out of scope for this milestone's concerns per the brief's own instruction.

---

## 5. Duplicate behavior

`find_duplicate(db, item) -> Optional[int]` — exact match on **`(role, difficulty, question_text)`**, not `question_text` alone. This scope was derived directly from the audit: several legitimate existing tests reuse identical question text across different difficulty tiers, which is not a selection-relevant duplicate (selection always filters by exact role+difficulty first). A global text-uniqueness rule would have broken that already-passing, legitimate pattern. Matching is exact string comparison only — no normalization, case-folding, or fuzzy matching.

**Duplicate-handling policy: skip, never overwrite, never delete.** Of the three options the brief named:
- *Reject* was rejected — one already-present question shouldn't fail an entire import batch.
- *Explicit update* was rejected — risks silently clobbering existing, possibly hand-curated content; left as a deliberate, separate future decision if ever needed.
- **Skip** was chosen — the conflict is reported clearly (`existing_id`), and the existing row is never mutated or removed, under any circumstance.

No DB-level unique constraint was added — a validation-level/application check was judged sufficient and lower-risk, per the brief's explicit guidance ("do not add a blind/risky DB unique constraint").

---

## 6. Seed/import mechanism

`import_questions(db, items, dry_run=False) -> ImportReport` (`backend/services/question_bank_authoring.py`) — a plain Python function operating on structured `QuestionBankItem`s, not a file-format parser (JSON/YAML import, if ever wanted, is a thin wrapper around this that was judged unnecessary scope for this milestone — the structured dataclass list *is* the import format). For each item, in order: validate → check DB + in-batch duplicates → create (or, in dry-run, report the would-be outcome without writing anything).

- **Determinism:** identical input always produces identical outcomes; items are processed strictly in order; no randomness anywhere.
- **Dry-run:** makes zero database changes — no `db.add()`, no `db.flush()`, no `db.commit()` — while still producing a complete, accurate report of what would be created, skipped as a duplicate, or rejected as invalid. Verified by `test_dry_run_creates_no_rows` and `test_dry_run_still_reports_what_would_happen`.
- **Clear error reporting:** every rejected item carries its specific validation errors; every skipped duplicate carries the conflicting existing row's id.
- **No accidental overwrite:** enforced by the skip policy above, verified by `test_duplicate_import_does_not_overwrite_existing_row` and `test_duplicate_row_is_never_deleted`.
- **One bad item never aborts the batch** — every item gets its own independent outcome, verified by `test_rejected_item_does_not_abort_the_whole_batch`.

No HTTP endpoint and no web admin UI were built — confirmed by the audit that none is architecturally expected, and the brief's explicit instruction not to expand scope without that proof.

---

## 7. Test-helper integration

`tests/conftest.py`'s `seed_questions()` — the repository's only pre-existing `QuestionBank`-creating path — now builds `QuestionBankItem`s from its existing input format (unchanged public signature: still accepts 2-tuples `(text, keywords)` or 3-tuples `(text, keywords, topic)`) and calls `import_questions(db_session, items, dry_run=False)` directly, the exact same function and validation rules real authoring would use. If validation or duplicate detection ever rejects something it's asked to seed, it raises an `AssertionError` immediately with the specific item and reason, rather than silently seeding invalid data or silently dropping it.

One existing test, `test_mismatched_structured_topics_never_fuzzy_match` (`test_question_engine_phase3.py`), depended on seeding rows with non-taxonomy topic values (`"ML"`, `"Machine learning basics"`) to exercise `QuestionSelectionPolicy`'s non-fuzzy string comparison — now correctly rejected by the new validation before reaching the database. It was rewritten to construct `QuestionCandidate` objects directly instead of going through `seed_questions()`/the database, matching the style `test_question_selection_policy.py` already uses for pure-policy unit tests, since the test's real intent (verifying the policy's exact-match logic) never required persisting anything. This was the **only** existing test affected by the refactor; the full suite was re-run and confirmed green afterward.

---

## 8. Migration / data-safety impact

**No new migration was added, and none was needed.** This milestone adds no new column, no new table, and no new constraint to `QuestionBank` — it only adds an application-level validation and import layer in front of the existing schema. No existing row is read, modified, or deleted by anything in this milestone, confirmed by the audit's finding that `find_duplicate()` only ever *checks* candidate items against the database, never iterates over or rewrites pre-existing rows. No real database was touched or is reachable from this session.

---

## 9. Tests added + total

**36 new tests** (`backend/tests/test_question_engine_phase4.py`), covering all 15 brief-listed scenarios and more:

1. `test_valid_item_is_accepted`
2. `test_empty_or_whitespace_question_text_rejected` (parametrized: empty, whitespace, tab/newline, `None`)
3. `test_unsupported_difficulty_rejected`
4. `test_difficulty_is_not_silently_coerced`
5. `test_expert_difficulty_not_yet_accepted`
6. `test_all_three_real_difficulties_accepted`
7. `test_unsupported_topic_rejected`
8. `test_topic_never_silently_mapped_to_general`
9. `test_null_topic_is_valid`
10. `test_all_three_taxonomy_topics_accepted`
11. `test_expected_keywords_none_is_valid`
12. `test_expected_keywords_with_real_tokens_is_valid`
13. `test_expected_keywords_with_no_usable_tokens_rejected` (parametrized: bare comma, repeated commas, whitespace, spaced-out commas)
14. `test_empty_or_whitespace_role_rejected` (parametrized: empty, whitespace, `None`)
15. `test_free_text_role_is_accepted`
16. `test_exact_duplicate_is_detected`
17. `test_same_text_different_difficulty_is_not_a_duplicate`
18. `test_same_text_different_role_is_not_a_duplicate`
19. `test_duplicate_import_does_not_overwrite_existing_row`
20. `test_duplicate_row_is_never_deleted`
21. `test_import_is_deterministic_across_repeated_calls`
22. `test_in_batch_duplicates_are_also_caught`
23. `test_rejected_item_does_not_abort_the_whole_batch`
24. `test_dry_run_creates_no_rows`
25. `test_dry_run_still_reports_what_would_happen`
26. `test_taxonomy_module_is_what_validation_uses`
27. `test_resolve_conservative_topic_only_ever_returns_taxonomy_members_or_none`
28. `test_seed_questions_default_call_still_works`

(Several of the above are parametrized, expanding to the 36 total collected test cases.)

All 15 of the brief's listed scenarios are covered: valid item accepted; empty question rejected; unsupported difficulty rejected; unsupported topic rejected; `NULL` topic handled correctly; invalid expected keywords rejected; invalid role rejected; exact duplicate detected; duplicate does not overwrite; deterministic seed/import behavior; dry-run makes no DB changes; structured taxonomy is the single source of truth; existing test seeding still works; existing interview tests remain green (full-suite run below); `QuestionSelectionPolicy` behavior remains unchanged (zero code changes to that file, and its own 16-test suite passes unmodified).

**Total: 165 tests passed** (129 from prior milestones + 36 new), run 3 consecutive times with zero flakiness:

```
=== RUN 1 ===  165 passed in 22.72s
=== RUN 2 ===  165 passed in 22.62s
=== RUN 3 ===  165 passed in 27.73s
```

---

## 10. Documentation

- `docs/QUESTION_ENGINE_PHASE4_AUDIT.md` — new, pre-implementation audit (written first, per the milestone's requirement).
- `docs/QUESTION_ENGINE.md` — new "Question Engine — Phase 4: QuestionBank Authoring & Validation Foundation" section: authoring contract, validation rules, centralized taxonomy, duplicate behavior, import mechanism, test-helper integration, migration/data-safety impact, existing-data handling, future admin UI considerations (explicitly not built), and limitations.
- `docs/ARCHITECTURE.md` — brief note added after the Phase 3 entry, describing the new authoring/validation layer and confirming it sits *before* the selection diagram, never inside it.
- `docs/PHASE9_QUESTION_ENGINE_PHASE4_REPORT.md` — this report.

---

## 11. Limitations

- There is still no admin UI and no HTTP endpoint — `import_questions()` is only reachable from Python (the test suite today; a future script or endpoint later, if ever approved). A non-engineer cannot author questions through this milestone's work alone. **This is not an admin console.**
- Role remains unvalidated free text beyond "not empty" — there is still no role taxonomy anywhere in the system, matching the audit's finding. Introducing one is out of scope here.
- `expected_keywords` validation only checks for "at least one usable comma-separated token" — it does not validate keyword *content* (relevance to the question text). That remains a human authoring-time judgment call.
- Duplicate detection is exact-string, same-`(role, difficulty, question_text)` only. A near-duplicate (reworded question, or the same question under a slightly different role spelling) is not detected — a deliberate scope limit, not an oversight.
- The taxonomy remains the same 3 labels introduced in Phase 3 — this milestone does not expand it; expanding it is a one-line, deliberate, reviewed future change, not something the import format can silently do on its own.
- Per the explicit scope boundary, this milestone does **not** implement multi-topic weighted preference, LLM/dynamic question generation, RAG, resume/project/GitHub intelligence, company-specific questions, candidate intelligence, adaptive difficulty changes, voice/video, coding, system design, agentic workflows, recruiter/B2B features, or any admin frontend/HTTP endpoint.

---

## 12. Recommended next milestone

Proposed, not started. Two reasonable directions, both previously surfaced and still open:

**(a) Multi-topic weighted preference** (deferred from the Phase 2 and Phase 3 reports) — if a user has 2+ simultaneously-qualifying weak topics, rank them (e.g. by weak-answer count) instead of always taking the first alphabetically. Explicitly excluded from this milestone per the brief's own instruction ("Do NOT implement multi-topic weighted preference yet").

**(b) A minimal, explicitly-scoped authoring entry point** — now that validation and import exist as a tested backend utility, a future milestone could decide whether a narrow CLI script (not a web UI, not an HTTP endpoint) is worth adding on top of `import_questions()` for an operator to actually run an import from a file, closing the gap the audit found (no way to populate `QuestionBank` today outside direct database access or the test helper).

Waiting for your direction before starting either or anything else.
