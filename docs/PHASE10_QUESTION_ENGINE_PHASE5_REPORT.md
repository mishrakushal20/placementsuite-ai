# Question Engine — Phase 5: CLI-Based QuestionBank Import — Milestone Report

## 1. Audit findings
Full detail in `docs/QUESTION_ENGINE_PHASE5_AUDIT.md` (written before code). Key points: `import_questions()` already provides validation, duplicate detection, dry-run and a single end-of-batch commit; `db.database` + `core.config` give one session configuration that fails fast without `DATABASE_URL`; no `scripts/` dir, CLI, or CLI framework existed, so stdlib `argparse` and JSON were used; `validate_question_bank_item()` assumes well-typed input, so the CLI must type-check raw JSON itself.

## 2. Files changed
New only: `backend/scripts/__init__.py`, `backend/scripts/import_questions_cli.py`, `backend/scripts/sample_questions.json`, `backend/tests/test_question_engine_phase5.py`, `docs/QUESTION_ENGINE_PHASE5_AUDIT.md`, this report. Updated: `docs/QUESTION_ENGINE.md`, `docs/ARCHITECTURE.md`. No existing code module modified; no migration.

## 3. CLI command and flags
`python -m scripts.import_questions_cli FILE.json [--apply]` (from `backend/`). `--apply` is the only flag; default is dry-run.

## 4. JSON contract
Array of objects; required `question_text`, `role`, `difficulty` (strings); optional `expected_keywords`, `topic` (string or null); unknown keys rejected. Value rules come unchanged from Phase 4.

## 5. Dry-run and apply semantics
Dry-run: no commit and no DDL (a missing table is an error, not created). The whole file is validated (structure + the unchanged pure `validate_question_bank_item()`) before any database access; invalid input exits 3 with no connection, no `create_all`, no writes. `--apply` on fully valid input then runs the idempotent `create_all` (same as `main.py`) and the real import. Duplicates are skipped, never overwritten; the first in-file occurrence wins.

## 6. Transaction/error behavior
Single commit at the end (atomic). Any invalid item (either mode) → exit 3 before the database is touched. `SQLAlchemyError` → rollback, exit 4, only the exception class name printed. Exit codes: 0 ok, 1 bad file, 2 usage, 3 invalid items, 4 database failure. No URLs or credentials printed. One fix made during testing: an in-file duplicate under `--apply` was first labeled "existing row id=N" (it matched the row just flushed); the report now correctly says "identical earlier item in this file".

## 6a. Post-review blocker fix
Originally `run()` called `create_all` before all items were validated, so an invalid `--apply` run (exit 3) could still create tables on a fresh database. Fixed: validation of every item now precedes any database access. Regression tests (subprocess on a fresh SQLite file, `--apply` and dry-run, structural and value errors; plus an in-process test forbidding `create_all`/queries) fail on the old code and pass now. Also added: valid `--apply` creates tables and imports; dry-run on a fresh DB creates nothing; dry-run on existing tables inserts nothing. Trade-off: with invalid input, duplicates are not reported.

## 7. Tests added and total
35 new tests (valid parse, optional fields, sample file, malformed JSON, missing file, invalid roots, empty array, six structural-error cases, default dry-run with commit forbidden, dry-run not creating tables, apply, duplicate non-overwrite, in-file duplicates, validation errors, apply-aborts-on-invalid, commit failure rollback with secret not leaked, usage error, `--help` without a database, end-to-end subprocess on a throwaway SQLite file). **Total 200 passed** (165 + 35), three consecutive full runs, no flakiness.

## 8. Documentation
Phase 5 section in `docs/QUESTION_ENGINE.md` (format, command, dry-run output, apply, exit codes, config, duplicates, limitations), `docs/ARCHITECTURE.md` note, the audit, and a valid-only sample JSON.

## 9. Limitations
Invalid-item all-or-nothing is CLI policy, not library behavior; duplicates aren't reported when input is invalid; no update/delete path; concurrent writers between preview and commit are possible (no DB unique constraint by design); only JSON; role free text; three-label taxonomy; not tested against a real Postgres (SQLite only); not an admin console.

## 10. Recommended next milestone (proposed, not started)
Either multi-topic weighted preference (long-deferred), or an explicit, audited `--update` path for correcting existing questions. Awaiting your direction.
