# PostgreSQL Compatibility and CLI Error Hardening — Milestone Report

## Scope delivered
1. **CLI error hardening** (`backend/scripts/import_questions_cli.py`): invalid URL scheme (`postgres://`), unparsable URL, missing driver, missing configuration and unexpected database-phase errors now give one sanitized line and exit 4 (documented meaning widened to "database, driver or configuration failure"; no new exit code). Database errors include the SQLSTATE when the driver provides one. File problems (exit 1) no longer depend on database configuration; invalid items (exit 3) still precede any database access.
2. **Preflight**: if `question_bank` exists, every model column must be present before any write (including `create_all`); a missing `topic` stops with a message naming migration 0005. No migration is ever run by the CLI.
3. **Pins** (`backend/requirements.txt`): `sqlalchemy==2.0.55`, `psycopg2-binary==2.9.10`; `.env.example` now shows `postgresql+psycopg2://`.
4. **Tests**: 16 new hermetic tests in `test_question_engine_phase5.py` (51 total there) and 5 opt-in PostgreSQL tests in `test_postgres_optin.py`.
5. **Runbook §2.6 corrected**, Appendix A added with the sandbox rehearsal record.

## Dependency choice
Candidates tested on a throwaway PostgreSQL 16 with psycopg2-binary 2.9.10: SQLAlchemy **2.0.55** and **2.1.5** both passed the full suite (200 tests) and the CLI end-to-end with the explicit `+psycopg2` URL. The difference is the default driver: under 2.0.55 a plain `postgresql://` URL selects psycopg2; under 2.1.5 it selects psycopg (v3) and fails with `ModuleNotFoundError` because only psycopg2 is installed. 2.0.55 (latest 2.0.x) was pinned because it keeps the existing URL form working, minimises behavioural change, and matches the driver the project already installs. psycopg2-binary 2.9.10 is a long-established release supporting PostgreSQL 16; newer 2.9.11–2.9.13 were not tested. Impact: anyone currently on SQLAlchemy 2.1.x will be moved to 2.0.55 on the next install; other requirements are unpinned and unchanged. After the sandbox reset the 2.0.55 + 2.9.10 combination was re-verified (Python 3.13, PostgreSQL 16.15); the 2.1.5 comparison was run earlier in the session on Python 3.11 / PostgreSQL 16.13 and not repeated.

## Limitations
- Not run against your database or any managed service; backup/restore steps (runbook §3) were not rehearsed.
- Other dependencies remain unpinned.
- When any item is invalid, duplicates are not reported (no database access).
- The opt-in PostgreSQL tests are not part of the default run.
- Repository history note: the sandbox was reset during this milestone and the original `.git` history was lost; the repository was restored from the delivered Phase 5 ZIP (content of `399403d`) as a new baseline commit, and this milestone's changes were re-applied on top.
