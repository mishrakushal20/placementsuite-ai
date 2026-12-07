"""
Question Engine Phase 5 -- command-line QuestionBank import.

A thin operator-facing wrapper around
services.question_bank_authoring.import_questions(). It adds exactly
three things and nothing else:

  1. Reading a JSON file and checking its STRUCTURE (valid JSON, an
     array of objects, known keys only, string-typed fields), so that
     untrusted file input can never reach QuestionBankItem with a wrong
     Python type (validate_question_bank_item assumes well-typed input).
  2. Opening a session from the application's existing configuration
     (db.database / core.config) -- no second connection setup.
  3. Printing a report and mapping outcomes to exit codes.

All VALUE validation (difficulty, topic taxonomy, empty text, keyword
tokens) and all duplicate detection stays in question_bank_authoring;
nothing is reimplemented here.

Usage (from the backend/ directory, DATABASE_URL set as for the app):

    python -m scripts.import_questions_cli FILE.json            # dry-run
    python -m scripts.import_questions_cli FILE.json --apply    # real import

Exit codes:
    0  success: nothing invalid (skipped duplicates are NOT a failure)
    1  input file unusable: unreadable, malformed JSON, bad root, empty
    2  command-line usage error (argparse)
    3  one or more invalid items (structural or validation); detected
       BEFORE any database access, so nothing is written or created
    4  database, driver or configuration failure (missing/invalid
       DATABASE_URL, unknown URL scheme, missing driver, connection or
       permission error, missing question_bank column, any unexpected
       error during the database phase); transaction rolled back

Diagnostics are sanitized: the database URL, host, user and password are
never printed -- only fixed messages, exception CLASS names, and
PostgreSQL SQLSTATE codes (five-character error classes, not secrets).
The CLI never runs migrations; if question_bank lacks a required column
(e.g. topic) it stops and tells the operator which migration to apply.
"""

import argparse
import json
import os
import re
import sys
import types
from typing import Any, List, Optional, Tuple

EXIT_OK = 0
EXIT_BAD_FILE = 1
EXIT_USAGE = 2  # reserved: argparse uses 2 for usage errors
EXIT_INVALID_ITEMS = 3
EXIT_DB_FAILURE = 4

REQUIRED_KEYS = ("question_text", "role", "difficulty")
OPTIONAL_KEYS = ("expected_keywords", "topic")
ALLOWED_KEYS = frozenset(REQUIRED_KEYS + OPTIONAL_KEYS)


class InputFileError(Exception):
    """The file as a whole cannot be processed (exit code 1)."""


def parse_input_file(path: str):
    """Read and structurally validate the file WITHOUT importing any
    application module (so file problems are reported even when the
    database configuration is broken). Returns (entries, structural_errors)
    where entries is a list of (1-based position, dict). Raises
    InputFileError for file-level problems."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = fh.read()
    except OSError as exc:
        raise InputFileError(f"cannot read {path!r}: {exc.strerror or exc}")
    except UnicodeDecodeError:
        raise InputFileError(f"{path!r} is not valid UTF-8 text")

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputFileError(
            f"malformed JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        )

    if not isinstance(data, list):
        raise InputFileError(
            f"root must be a JSON array of question objects; got {type(data).__name__}"
        )
    if not data:
        raise InputFileError("file contains an empty array; nothing to import")

    entries: List[Tuple[int, Any]] = []
    errors: List[Tuple[int, List[str]]] = []
    for pos, entry in enumerate(data, start=1):
        problems = _structural_problems(entry)
        if problems:
            errors.append((pos, problems))
        else:
            entries.append((pos, entry))
    return entries, errors


def _to_items(entries, item_cls):
    return [(pos, item_cls(
        question_text=e["question_text"],
        role=e["role"],
        difficulty=e["difficulty"],
        expected_keywords=e.get("expected_keywords"),
        topic=e.get("topic"),
    )) for pos, e in entries]


def load_items(path: str):
    """parse_input_file + construction of QuestionBankItem objects.
    Returns (items, structural_errors); items are (position, item)."""
    from services.question_bank_authoring import QuestionBankItem
    entries, errors = parse_input_file(path)
    return _to_items(entries, QuestionBankItem), errors


def _structural_problems(entry: Any) -> List[str]:
    if not isinstance(entry, dict):
        return [f"item must be a JSON object; got {type(entry).__name__}"]
    problems: List[str] = []
    for key in REQUIRED_KEYS:
        if key not in entry:
            problems.append(f"missing required field {key!r}")
        elif not isinstance(entry[key], str):
            problems.append(
                f"field {key!r} must be a string; got {type(entry[key]).__name__}"
            )
    for key in OPTIONAL_KEYS:
        if key in entry and entry[key] is not None and not isinstance(entry[key], str):
            problems.append(
                f"field {key!r} must be a string or null; got {type(entry[key]).__name__}"
            )
    unknown = sorted(set(entry) - ALLOWED_KEYS)
    if unknown:
        problems.append(
            f"unknown field(s) {unknown}; allowed fields are {sorted(ALLOWED_KEYS)}"
        )
    return problems


# ---------------------------------------------------------------------------
# Sanitized diagnostics. Nothing below ever prints str(exception), the
# database URL, or any part of it that is not on a fixed allow-list.
# ---------------------------------------------------------------------------

#: URL schemes that are safe to echo back (fixed, non-secret vocabulary).
#: Anything else is reported as "unrecognized" because a malformed URL
#: could place a credential where a scheme is expected.
_KNOWN_SCHEMES = frozenset({
    "postgres", "postgresql", "postgresql+psycopg2", "postgresql+psycopg",
    "postgresql+pg8000", "postgresql+asyncpg", "mysql", "mysql+pymysql",
    "sqlite", "oracle", "mssql",
})

_SAFE_MODULE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,60}$")
_SQLSTATE = re.compile(r"^[0-9A-Z]{5}$")


class AppConfigError(Exception):
    """Application/database configuration could not be loaded; the
    message is already sanitized and safe to print."""


def _configured_scheme() -> str:
    url = os.environ.get("DATABASE_URL", "")
    head, sep, _ = url.partition("://")
    head = head.strip().lower()
    return head if sep and head in _KNOWN_SCHEMES else "unrecognized"


def _describe_config_error(exc: BaseException) -> str:
    """Map an exception raised while importing the application's
    database configuration to a fixed, sanitized message."""
    try:
        from sqlalchemy.exc import ArgumentError, NoSuchModuleError
    except ImportError:
        return ("SQLAlchemy is not installed. Install the pinned dependencies "
                "with 'pip install -r requirements.txt'.")

    if isinstance(exc, NoSuchModuleError):  # subclass of ArgumentError: test first
        scheme = _configured_scheme()
        hint = (" 'postgres://' is not accepted by SQLAlchemy; use "
                "'postgresql+psycopg2://'." if scheme == "postgres" else
                " Use e.g. 'postgresql+psycopg2://user:password@host:5432/dbname'.")
        return (f"DATABASE_URL names a database dialect/driver that SQLAlchemy "
                f"does not recognize (scheme: {scheme}).{hint}")
    if isinstance(exc, ArgumentError):
        return ("DATABASE_URL could not be parsed. Expected form: "
                "'postgresql+psycopg2://user:password@host:5432/dbname' "
                "(special characters in the password must be percent-encoded).")
    if isinstance(exc, ImportError):
        name = getattr(exc, "name", None)
        shown = f" '{name}'" if name and _SAFE_MODULE_NAME.match(name) else ""
        return (f"a required Python module{shown} is not installed, most likely "
                f"the database driver. Install the pinned dependencies with "
                f"'pip install -r requirements.txt' (PostgreSQL needs psycopg2-binary).")
    if isinstance(exc, RuntimeError):
        return ("required configuration is missing: DATABASE_URL and "
                "JWT_SECRET_KEY must be set in the environment (see "
                "backend/.env.example).")
    return (f"unexpected error while loading the application configuration "
            f"({type(exc).__name__}).")


def _load_application():
    """Import everything that needs the application configuration, with
    sanitized failure reporting. Creating the SQLAlchemy engine does NOT
    open a connection."""
    try:
        from db.database import SessionLocal, engine
        from db.models import Base, QuestionBank
        from services.question_bank_authoring import (
            QuestionBankItem, import_questions, validate_question_bank_item,
        )
        from sqlalchemy import inspect
        from sqlalchemy.exc import SQLAlchemyError
    except Exception as exc:  # noqa: BLE001 -- deliberately broad, message is sanitized
        raise AppConfigError(_describe_config_error(exc)) from None
    return types.SimpleNamespace(
        SessionLocal=SessionLocal, engine=engine, Base=Base,
        QuestionBank=QuestionBank, QuestionBankItem=QuestionBankItem,
        import_questions=import_questions,
        validate=validate_question_bank_item,
        inspect=inspect, SQLAlchemyError=SQLAlchemyError,
    )


def _db_failure_message(exc: BaseException) -> str:
    code = getattr(getattr(exc, "orig", None), "pgcode", None)
    detail = type(exc).__name__
    if isinstance(code, str) and _SQLSTATE.match(code):
        detail += f", SQLSTATE {code}"
    return (f"ERROR: database failure ({detail}); "
            f"transaction rolled back, nothing was committed.\n")


def _missing_columns(app) -> List[str]:
    """Columns the ORM model expects on question_bank that the live table
    lacks. Only meaningful when the table exists."""
    present = {c["name"] for c in app.inspect(app.engine).get_columns("question_bank")}
    return [c.name for c in app.QuestionBank.__table__.columns if c.name not in present]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m scripts.import_questions_cli",
        description="Import QuestionBank items from a JSON file. Dry-run by "
                    "default: nothing is written unless --apply is given.",
    )
    p.add_argument("file", help="path to a JSON file (array of question objects)")
    p.add_argument("--apply", action="store_true",
                   help="actually write to the database (default is dry-run)")
    return p


def _print_report(out, mode, path, total, structural, report, positions):
    created = report.created if report else []
    dupes = report.skipped_duplicates if report else []
    rejected = report.rejected if report else []
    verb = "Would create" if mode == "dry-run" else "Created"
    out.write(f"Mode: {'DRY-RUN (no database changes)' if mode == 'dry-run' else 'APPLY'}\n")
    out.write(f"File: {path}\n")
    out.write(f"Items in file: {total}\n")
    out.write(f"  {verb}: {len(created)}\n")
    out.write(f"  Skipped duplicates (already in database or earlier in file): {len(dupes)}\n")
    out.write(f"  Invalid (structure errors): {len(structural)}\n")
    out.write(f"  Invalid (validation errors): {len(rejected)}\n")
    for pos, msgs in structural:
        for m in msgs:
            out.write(f"  [item {pos}] STRUCTURE ERROR: {m}\n")
    if report:
        # In apply mode an in-file duplicate is found via the row this very
        # run just flushed, so it carries that row's id; label it correctly.
        made_here = {r.created_id for r in created if r.created_id is not None}
        for pos, r in zip(positions, report.results):
            if r.outcome == "rejected":
                for m in r.errors:
                    out.write(f"  [item {pos}] VALIDATION ERROR: {m}\n")
            elif r.outcome == "skipped_duplicate":
                where = (f"existing row id={r.existing_id}"
                         if r.existing_id is not None and r.existing_id not in made_here
                         else "identical earlier item in this file")
                out.write(f"  [item {pos}] SKIPPED DUPLICATE ({where}); not modified\n")


def _print_invalid_report(out, mode, path, total, structural, rejected):
    out.write(f"Mode: {'DRY-RUN' if mode == 'dry-run' else 'APPLY'} "
              f"(aborted before any database access)\n")
    out.write(f"File: {path}\n")
    out.write(f"Items in file: {total}\n")
    out.write(f"  Invalid (structure errors): {len(structural)}\n")
    out.write(f"  Invalid (validation errors): {len(rejected)}\n")
    out.write("  Duplicates were not evaluated (the database was not contacted).\n")
    for pos, msgs in structural:
        for m in msgs:
            out.write(f"  [item {pos}] STRUCTURE ERROR: {m}\n")
    for pos, msgs in rejected:
        for m in msgs:
            out.write(f"  [item {pos}] VALIDATION ERROR: {m}\n")
    out.write("Nothing was written: invalid input is rejected before the database is touched.\n")


def run(argv: Optional[List[str]] = None, out=None, err=None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    args = build_parser().parse_args(argv)  # exits with 2 on usage error
    mode = "apply" if args.apply else "dry-run"

    # File problems are reported first and never need the database
    # configuration (exit 1).
    try:
        entries, structural = parse_input_file(args.file)
    except InputFileError as exc:
        err.write(f"ERROR: {exc}\n")
        return EXIT_BAD_FILE
    total = len(entries) + len(structural)

    # Loading the application config creates the engine object only; it
    # does not connect. Broken URL/driver/config -> sanitized exit 4.
    try:
        app = _load_application()
    except AppConfigError as exc:
        err.write(f"ERROR: {exc}\n")
        return EXIT_DB_FAILURE
    items = _to_items(entries, app.QuestionBankItem)
    positions = [pos for pos, _ in items]
    bare_items = [item for _, item in items]

    # Validate EVERYTHING before any database access (no connection, no
    # create_all, no queries). validate_question_bank_item is the
    # unchanged Phase 4 function and is pure; duplicate detection is the
    # only check that needs the database, and it is not an "invalid"
    # condition. Any invalid item therefore means exit 3 with zero
    # database effects, in dry-run and --apply alike.
    pre_rejected = []
    for pos, item in items:
        result = app.validate(item)
        if not result.ok:
            pre_rejected.append((pos, result.errors))
    if structural or pre_rejected:
        _print_invalid_report(out, mode, args.file, total, structural, pre_rejected)
        return EXIT_INVALID_ITEMS

    db = None
    try:
        # Preflight, before ANY write (including create_all): if the table
        # exists it must have every column the model expects. create_all
        # never alters an existing table, so a missing column (typically
        # topic, migration 0005) would otherwise fail late and confusingly.
        # The CLI never runs migrations.
        if app.inspect(app.engine).has_table("question_bank"):
            missing = _missing_columns(app)
            if missing:
                hint = (" Apply backend/db/migrations/0005_question_bank_topic.sql "
                        "yourself (see docs/POSTGRES_VERIFICATION_RUNBOOK.md)."
                        if "topic" in missing else
                        " Update the schema to match backend/db/models.py.")
                err.write(f"ERROR: table 'question_bank' is missing required "
                          f"column(s): {', '.join(missing)}.{hint} The import tool "
                          f"does not run migrations. Nothing was changed.\n")
                return EXIT_DB_FAILURE
        elif not args.apply:
            err.write("ERROR: table 'question_bank' does not exist; a dry-run "
                      "will not create it. Start the app once or use --apply.\n")
            return EXIT_DB_FAILURE

        if args.apply:
            # Same idempotent bootstrap main.py performs; creates missing
            # tables only, never alters existing ones. Skipped in dry-run
            # because it would be a persistent database change.
            app.Base.metadata.create_all(bind=app.engine)

        db = app.SessionLocal()
        # import_questions flushes per row and commits ONCE at the end
        # (and never in dry-run), so a real import is all-or-nothing at
        # the database level.
        report = app.import_questions(db, bare_items, dry_run=not args.apply)
        if not args.apply:
            db.rollback()
        _print_report(out, mode, args.file, total, structural, report, positions)
        return EXIT_OK
    except app.SQLAlchemyError as exc:
        if db is not None:
            db.rollback()
        err.write(_db_failure_message(exc))
        return EXIT_DB_FAILURE
    except Exception as exc:  # noqa: BLE001 -- never leak a traceback/URL
        if db is not None:
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass
        err.write(f"ERROR: unexpected failure ({type(exc).__name__}); "
                  f"transaction rolled back, nothing was committed.\n")
        return EXIT_DB_FAILURE
    finally:
        if db is not None:
            db.close()


if __name__ == "__main__":
    sys.exit(run())
