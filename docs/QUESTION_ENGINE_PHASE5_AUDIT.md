# Question Engine Phase 5 — Pre-Implementation Audit: CLI-Based QuestionBank Import

Written before any code change, per the milestone's explicit requirement. Covers: the existing authoring utility, database session configuration, topic taxonomy, validation rules, duplicate handling, and repository conventions for scripts/CLI tools — and confirms how a CLI can safely initialize the application database without duplicating configuration.

---

## 1. The existing authoring utility (`backend/services/question_bank_authoring.py`)

Phase 4 already provides everything a CLI needs as a library, with zero changes required to this module:

- `QuestionBankItem(question_text, role, difficulty, expected_keywords=None, topic=None)` — the structured input contract.
- `validate_question_bank_item(item) -> ValidationResult` — explicit, non-coercive field validation (empty text/role, unsupported difficulty, unsupported topic, zero-token keywords).
- `find_duplicate(db, item) -> Optional[int]` — exact `(role, difficulty, question_text)` match.
- `import_questions(db, items, dry_run=False) -> ImportReport` — validates each item, checks DB + in-batch duplicates, creates rows (or, in dry-run, only reports what would happen), and performs exactly **one `db.commit()` call at the very end**, only when `dry_run=False`. Individual `db.add()` + `db.flush()` calls happen per created item before that single commit.

**Audit conclusion:** the CLI's job is to (a) read and structurally validate a JSON file into a `List[QuestionBankItem]`, (b) open a database session using the application's existing configuration, (c) call `import_questions()` exactly as `tests/conftest.py`'s `seed_questions()` already does, and (d) format the resulting `ImportReport` for a terminal. No validation or duplicate-detection logic needs to be — or should be — reimplemented in the CLI.

**Important edge case found:** `validate_question_bank_item()` assumes its input is already a well-typed `QuestionBankItem` (e.g. it calls `item.question_text.strip()` directly). If a CLI naively passed a JSON value of the wrong type straight through — a number where `question_text` should be a string, for example — this would raise an uncaught `AttributeError` deep inside the authoring module, not a clean validation error. **This means the CLI needs its own structural/type validation pass on the raw JSON, before constructing any `QuestionBankItem`,** so that malformed input is always reported as a clear error rather than crashing. This is a new, CLI-only concern — it does not require touching `question_bank_authoring.py`, because that module's contract (`QuestionBankItem` fields are already the right Python types) is reasonable for it to assume; the CLI is simply the one component responsible for upholding that contract from untrusted file input.

---

## 2. Database session configuration (`backend/db/database.py`, `backend/core/config.py`)

```python
# db/database.py
engine = create_engine(DATABASE_URL, connect_args=_connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()
```

`DATABASE_URL` is read once, at import time, by `core/config.py`, which **fails fast** (`RuntimeError`) if the environment variable is unset — there is no silent fallback to a default database anywhere in this codebase. This is identical for the FastAPI app, the pytest suite (which sets `DATABASE_URL` to a local SQLite file before importing anything — see `tests/conftest.py`), and will be identical for the CLI: importing `db.database` picks up whatever `DATABASE_URL` is already set in the process environment, with zero duplicated connection logic.

**Table creation:** `main.py` calls `Base.metadata.create_all(bind=engine)` once at FastAPI startup — this is the *only* place table creation happens outside of a SQL migration file, and it is idempotent (`CREATE TABLE IF NOT EXISTS` semantics under the hood). The CLI needs this exact same call before it can safely query/write `QuestionBank`, because a CLI invocation may be the first thing run against a freshly-provisioned database (no FastAPI process has started yet). Calling `Base.metadata.create_all(bind=engine)` from the CLI is **not a migration and not a schema change** — it is reusing the application's own existing, already-idempotent bootstrap step, identically to what `main.py` already does. It creates missing tables only; it never alters or drops an existing one, and it is a no-op against a database that already has all current tables (which is the normal case for any already-running deployment).

**Audit conclusion:** the CLI imports `engine`, `SessionLocal`, and `Base` directly from `db.database` (and `QuestionBank` from `db.models`) — no new engine, no new connection string handling, no new environment variable. `DATABASE_URL` must already be set in the CLI's process environment exactly as it must be for the FastAPI app; this is unchanged, not duplicated.

---

## 3. Topic taxonomy (`backend/services/topic_taxonomy.py`)

`SUPPORTED_TOPICS = frozenset({"Python", "SQL", "Machine Learning"})`, with `is_supported_topic()`. Already consulted internally by `validate_question_bank_item()` — the CLI does not need to (and will not) duplicate this check; it is inherited for free by calling `import_questions()`. Per the brief, this milestone does not expand the taxonomy.

---

## 4. Validation rules (recap, unchanged — see Phase 4 report)

- `question_text`, `role`: non-empty, non-whitespace strings, required.
- `difficulty`: must be a member of `SUPPORTED_DIFFICULTIES` (`DifficultyLevel`, excluding `EXPERT`).
- `topic`: `None` always valid; non-`None` must be an exact taxonomy member.
- `expected_keywords`: `None` valid; if provided, must contain at least one non-empty comma-separated token.

All of the above is exercised through `validate_question_bank_item()`, untouched by this milestone.

---

## 5. Duplicate handling (recap, unchanged — see Phase 4 report)

Exact `(role, difficulty, question_text)` match. Skip-never-overwrite-never-delete. In-batch duplicates (two identical items in the same file) are already caught by `import_questions()`'s internal `seen_in_batch` set — the CLI gets this for free and must not reimplement it.

---

## 6. Repository conventions for scripts/CLI tools

A full repository scan (excluding `__pycache__`/`.pytest_cache`) found:

- **No `scripts/` directory anywhere in the repository.**
- **No existing CLI entry point anywhere** — no file in the entire codebase contains an `if __name__ == "__main__":` block.
- **No CLI framework is installed.** `backend/requirements.txt` lists `fastapi`, `uvicorn`, `sqlalchemy`, `psycopg2-binary`, `python-jose`, `passlib`, `bcrypt`, `pymupdf`, `python-multipart`, `sentence-transformers`, `scikit-learn`, `python-dotenv`, `pydantic`, plus `pytest`/`httpx` for testing. No `click`, `typer`, or similar.
- **Database migrations** (`backend/db/migrations/0001`–`0006`) are plain, hand-run `.sql` files with no runner script — confirming there is no existing "ops tooling" pattern this CLI should imitate beyond "a plain Python script."

**Audit conclusion:** there is no existing convention to match beyond the repository's general style (plain, well-commented Python, explicit docstrings explaining *why*, no framework introduced without a reason). Given no CLI framework is installed and the dependency list is otherwise deliberately minimal, this milestone uses Python's standard-library `argparse` — not a new dependency — rather than introducing `click`/`typer` for a single command. The script is placed at `backend/scripts/import_questions_cli.py`, a new `scripts/` directory, since `services/` is reserved for the app's own business logic (per the established layering: `routes/` → `services/` → `db/`) and a CLI entry point is neither.

---

## 7. Input format decision: JSON

The brief allows a deviation from JSON only if repository conventions give a clear reason otherwise. None were found — there is no existing YAML usage anywhere in the backend (`requirements.txt` has no `pyyaml`/`ruamel.yaml`), and JSON requires no new dependency (`json` is stdlib). **JSON is used, per the default.**

---

## 8. What this milestone does **not** touch

Confirmed unchanged by this audit, and verified unmodified after implementation (see test counts below): `question_bank_authoring.py`, `topic_taxonomy.py`, `question_selection_policy.py`, `interview_engine.py`, `difficulty_policy.py`, `db/models.py`, `tests/conftest.py`'s `seed_questions()`. This milestone adds new files only (the CLI script, its tests, a sample JSON file, and documentation) plus one new `scripts/` directory — it does not modify any existing module.
