"""Question Engine Phase 5 -- CLI QuestionBank import tests.

Run against the same throwaway SQLite database as every other test; no
real database is involved. The CLI is exercised through run(argv) with
captured output, plus two real-subprocess tests for the entry point.
"""
import io
import json
import os
import subprocess
import sys

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from db.models import QuestionBank
from scripts import import_questions_cli as cli
from tests.conftest import seed_questions

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _entry(**over):
    e = {"question_text": "What is a Python decorator?", "role": "backend",
         "difficulty": "easy", "expected_keywords": "decorator,function",
         "topic": "Python"}
    e.update(over)
    return e


def _write(tmp_path, data, raw=False):
    p = tmp_path / "q.json"
    p.write_text(data if raw else json.dumps(data), encoding="utf-8")
    return str(p)


def _run(args):
    out, err = io.StringIO(), io.StringIO()
    code = cli.run(args, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def _count(db_session):
    db_session.expire_all()
    return db_session.query(QuestionBank).count()


# 1 -----------------------------------------------------------------
def test_valid_json_parses_into_items(tmp_path):
    items, errors = cli.load_items(_write(tmp_path, [_entry(), _entry(topic=None, question_text="Other?")]))
    assert errors == []
    assert [pos for pos, _ in items] == [1, 2]
    assert items[0][1].topic == "Python" and items[1][1].topic is None


def test_optional_fields_may_be_omitted(tmp_path):
    items, errors = cli.load_items(_write(tmp_path, [
        {"question_text": "Q?", "role": "backend", "difficulty": "easy"}]))
    assert errors == [] and items[0][1].expected_keywords is None and items[0][1].topic is None


def test_sample_file_is_valid_and_not_imported():
    sample = os.path.join(BACKEND_DIR, "scripts", "sample_questions.json")
    items, errors = cli.load_items(sample)
    assert errors == [] and len(items) >= 1


# 2 -----------------------------------------------------------------
def test_malformed_json_exit_1(tmp_path):
    code, out, err = _run([_write(tmp_path, "[{not json", raw=True)])
    assert code == cli.EXIT_BAD_FILE and "malformed JSON" in err and "line" in err


def test_missing_file_exit_1(tmp_path):
    code, _, err = _run([str(tmp_path / "nope.json")])
    assert code == cli.EXIT_BAD_FILE and "cannot read" in err


# 3 -----------------------------------------------------------------
@pytest.mark.parametrize("data", [{"questions": []}, "text", 5, None])
def test_invalid_root_exit_1(tmp_path, data):
    code, _, err = _run([_write(tmp_path, data)])
    assert code == cli.EXIT_BAD_FILE and "root must be a JSON array" in err


def test_empty_array_exit_1(tmp_path):
    code, _, err = _run([_write(tmp_path, [])])
    assert code == cli.EXIT_BAD_FILE and "empty array" in err


# 4 -----------------------------------------------------------------
@pytest.mark.parametrize("entry,fragment", [
    ({"role": "backend", "difficulty": "easy"}, "missing required field 'question_text'"),
    (_entry(difficulty=3), "'difficulty' must be a string"),
    (_entry(topic=5), "'topic' must be a string or null"),
    (_entry(expected_keywords=["a"]), "'expected_keywords' must be a string or null"),
    (_entry(extra="x"), "unknown field"),
    ("just a string", "must be a JSON object"),
])
def test_structural_errors_reported(tmp_path, db_session, entry, fragment):
    code, out, _ = _run([_write(tmp_path, [entry])])
    assert code == cli.EXIT_INVALID_ITEMS
    assert "STRUCTURE ERROR" in out and fragment in out
    assert _count(db_session) == 0


# 5 / 6 -------------------------------------------------------------
def test_dry_run_is_default_and_writes_nothing(tmp_path, db_session, monkeypatch):
    def boom(self, *a, **k):
        raise AssertionError("dry-run must never commit")
    monkeypatch.setattr(Session, "commit", boom)
    code, out, _ = _run([_write(tmp_path, [_entry()])])
    assert code == 0 and "DRY-RUN" in out and "Would create: 1" in out
    assert _count(db_session) == 0


def test_dry_run_does_not_create_missing_table(tmp_path):
    from db.database import Base, engine
    Base.metadata.drop_all(bind=engine)
    code, _, err = _run([_write(tmp_path, [_entry()])])
    assert code == cli.EXIT_DB_FAILURE and "does not exist" in err
    from sqlalchemy import inspect
    assert not inspect(engine).has_table("question_bank")


# 7 -----------------------------------------------------------------
def test_apply_imports_valid_entries(tmp_path, db_session):
    data = [_entry(), _entry(question_text="What is SQL?", topic="SQL", role="backend")]
    code, out, _ = _run([_write(tmp_path, data), "--apply"])
    assert code == 0 and "Mode: APPLY" in out and "Created: 2" in out
    assert _count(db_session) == 2
    row = db_session.query(QuestionBank).filter_by(question_text="What is SQL?").one()
    assert row.topic == "SQL" and row.difficulty == "easy"


# 8 -----------------------------------------------------------------
def test_existing_duplicate_skipped_not_overwritten(tmp_path, db_session):
    seed_questions(db_session, role="backend", difficulty="easy",
                   questions=[("What is a Python decorator?", "original,keywords")])
    code, out, _ = _run([_write(tmp_path, [_entry(expected_keywords="changed")]), "--apply"])
    assert code == 0  # duplicates are not a failure
    assert "Skipped duplicates" in out and "SKIPPED DUPLICATE (existing row id=" in out
    assert _count(db_session) == 1
    row = db_session.query(QuestionBank).one()
    assert row.expected_keywords == "original,keywords" and row.topic is None


# 9 -----------------------------------------------------------------
def test_in_file_duplicates_first_wins_deterministically(tmp_path, db_session):
    data = [_entry(expected_keywords="first"), _entry(expected_keywords="second")]
    code, out, _ = _run([_write(tmp_path, data), "--apply"])
    assert code == 0 and "identical earlier item in this file" in out
    assert "[item 2] SKIPPED DUPLICATE" in out
    assert _count(db_session) == 1
    assert db_session.query(QuestionBank).one().expected_keywords == "first"


# 10 ----------------------------------------------------------------
def test_validation_errors_clear_and_distinct_from_duplicates(tmp_path, db_session):
    data = [_entry(difficulty="expert"), _entry(topic="General", question_text="B?"),
            _entry(question_text="   ")]
    code, out, _ = _run([_write(tmp_path, data)])
    assert code == cli.EXIT_INVALID_ITEMS
    assert out.count("VALIDATION ERROR") >= 3
    assert "difficulty must be one of" in out and "topic must be" in out
    assert "Invalid (validation errors): 3" in out and "Duplicates were not evaluated" in out
    assert _count(db_session) == 0


def test_apply_with_any_invalid_item_writes_nothing(tmp_path, db_session):
    data = [_entry(), _entry(question_text="B?", difficulty="nope")]
    code, out, _ = _run([_write(tmp_path, data), "--apply"])
    assert code == cli.EXIT_INVALID_ITEMS and "Nothing was written" in out
    assert _count(db_session) == 0


# 11 ----------------------------------------------------------------
def test_database_failure_rolls_back_and_exit_4(tmp_path, db_session, monkeypatch):
    def failing_commit(self):
        raise OperationalError("COMMIT", {}, Exception("secret-host-detail"))
    monkeypatch.setattr(Session, "commit", failing_commit)
    code, out, err = _run([_write(tmp_path, [_entry(), _entry(question_text="B?")]), "--apply"])
    assert code == cli.EXIT_DB_FAILURE
    assert "rolled back" in err and "OperationalError" in err
    assert "secret-host-detail" not in err + out  # driver detail never printed
    monkeypatch.undo()
    assert _count(db_session) == 0  # flushed rows were rolled back


# argument parsing / entry point ---------------------------------------
def test_usage_error_exit_2():
    with pytest.raises(SystemExit) as exc:
        cli.run([])
    assert exc.value.code == 2


def _subprocess(args, db_path):
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{db_path}",
               JWT_SECRET_KEY="x", ALLOWED_ORIGINS="http://localhost:3000")
    return subprocess.run([sys.executable, "-m", "scripts.import_questions_cli", *args],
                          cwd=BACKEND_DIR, env=env, capture_output=True, text=True)


def test_entry_point_help_needs_no_database(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    r = subprocess.run([sys.executable, "-m", "scripts.import_questions_cli", "--help"],
                       cwd=BACKEND_DIR, env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "--apply" in r.stdout


def test_entry_point_end_to_end_on_throwaway_database(tmp_path):
    db_path = tmp_path / "e2e.db"
    f = _write(tmp_path, [_entry()])
    r = _subprocess([f, "--apply"], db_path)
    assert r.returncode == 0, r.stderr
    assert "Created: 1" in r.stdout
    r2 = _subprocess([f, "--apply"], db_path)  # re-run: idempotent skip
    assert r2.returncode == 0 and "Skipped duplicates (already in database or earlier in file): 1" in r2.stdout
    assert str(db_path) not in r.stdout + r2.stdout  # connection string never printed


# --- blocker regression: invalid input must not touch the database at all ---
def _tables(db_path):
    import sqlite3
    con = sqlite3.connect(db_path)
    try:
        return [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
    finally:
        con.close()


@pytest.mark.parametrize("flags", [["--apply"], []])
@pytest.mark.parametrize("entry", [_entry(difficulty="expert"), {"role": "x"}])
def test_invalid_input_creates_no_tables_on_fresh_database(tmp_path, flags, entry):
    db_path = tmp_path / "fresh.db"
    r = _subprocess([_write(tmp_path, [_entry(), entry]), *flags], db_path)
    assert r.returncode == cli.EXIT_INVALID_ITEMS, r.stderr
    assert "Nothing was written" in r.stdout
    assert not db_path.exists() or _tables(db_path) == []


def test_valid_apply_creates_tables_and_imports_on_fresh_database(tmp_path):
    db_path = tmp_path / "fresh.db"
    r = _subprocess([_write(tmp_path, [_entry(), _entry(question_text="B?")]), "--apply"], db_path)
    assert r.returncode == 0, r.stderr
    assert "question_bank" in _tables(db_path)
    import sqlite3
    con = sqlite3.connect(db_path)
    assert con.execute("SELECT COUNT(*) FROM question_bank").fetchone()[0] == 2
    con.close()


def test_dry_run_on_fresh_database_creates_nothing(tmp_path):
    db_path = tmp_path / "fresh.db"
    r = _subprocess([_write(tmp_path, [_entry()])], db_path)  # valid, default dry-run
    assert r.returncode == cli.EXIT_DB_FAILURE and "does not exist" in r.stderr
    assert not db_path.exists() or _tables(db_path) == []


def test_dry_run_on_existing_tables_inserts_nothing(tmp_path):
    db_path = tmp_path / "ready.db"
    f = _write(tmp_path, [_entry()])
    assert _subprocess([f, "--apply"], db_path).returncode == 0
    f2 = _write(tmp_path, [_entry(question_text="New one?")])
    r = _subprocess([f2], db_path)
    assert r.returncode == 0 and "Would create: 1" in r.stdout
    import sqlite3
    con = sqlite3.connect(db_path)
    assert con.execute("SELECT COUNT(*) FROM question_bank").fetchone()[0] == 1
    con.close()


def test_invalid_input_makes_no_database_calls_in_process(tmp_path, monkeypatch):
    from sqlalchemy import MetaData
    def forbidden(*a, **k):
        raise AssertionError("database touched despite invalid input")
    monkeypatch.setattr(MetaData, "create_all", forbidden)
    monkeypatch.setattr(Session, "execute", forbidden)
    monkeypatch.setattr(Session, "query", forbidden)
    code, _, _ = _run([_write(tmp_path, [_entry(difficulty="nope")]), "--apply"])
    assert code == cli.EXIT_INVALID_ITEMS


# =====================================================================
# PostgreSQL Compatibility and CLI Error Hardening milestone
# =====================================================================
from sqlalchemy import text  # noqa: E402

CANARY = "S3cr3tPW-CANARY-9f3a"


def _clean_env(url=None):
    """Minimal environment for a fresh interpreter: no inherited
    DATABASE_URL (and no .env exists in backend/), so config errors
    are real."""
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
    env.update(JWT_SECRET_KEY="x", ALLOWED_ORIGINS="http://localhost:3000")
    if url is not None:
        env["DATABASE_URL"] = url
    return env


def _cli_subprocess(args, env):
    return subprocess.run([sys.executable, "-m", "scripts.import_questions_cli", *args],
                          cwd=BACKEND_DIR, env=env, capture_output=True, text=True)


def _no_leak(r, *secrets):
    blob = r.stdout + r.stderr
    for s in secrets:
        assert s not in blob, f"leaked {s!r}"
    assert "Traceback" not in blob


# --- configuration errors: sanitized, exit 4, never a traceback ---------
def test_missing_database_url_is_sanitized_exit_4(tmp_path):
    r = _cli_subprocess([_write(tmp_path, [_entry()])], _clean_env())
    assert r.returncode == cli.EXIT_DB_FAILURE
    assert "required configuration is missing" in r.stderr
    _no_leak(r)


@pytest.mark.parametrize("url,expect", [
    (f"postgres://user:{CANARY}@db.example.com:5432/app", "scheme: postgres"),
    (f"postgresql+nonexistentdriver://user:{CANARY}@db.example.com/app", "scheme: unrecognized"),
    (f"{CANARY.lower().replace('-', '')}://db.example.com/app", "scheme: unrecognized"),
])
def test_unknown_url_scheme_is_sanitized(tmp_path, url, expect):
    r = _cli_subprocess([_write(tmp_path, [_entry()])], _clean_env(url))
    assert r.returncode == cli.EXIT_DB_FAILURE
    assert expect in r.stderr and "postgresql+psycopg2" in r.stderr
    _no_leak(r, CANARY, CANARY.lower().replace("-", ""), "db.example.com")


@pytest.mark.parametrize("url", [
    f"{CANARY}://db.example.com/app",          # invalid scheme characters
    f"this is not a url {CANARY}",
    f"user:{CANARY}@db.example.com/app",       # credentials but no scheme
])
def test_unparsable_url_is_sanitized(tmp_path, url):
    r = _cli_subprocess([_write(tmp_path, [_entry()])], _clean_env(url))
    assert r.returncode == cli.EXIT_DB_FAILURE
    assert "could not be parsed" in r.stderr
    _no_leak(r, CANARY, "db.example.com")


def test_missing_driver_is_sanitized(tmp_path):
    import importlib.util
    if importlib.util.find_spec("pg8000"):
        pytest.skip("pg8000 happens to be installed")
    r = _cli_subprocess([_write(tmp_path, [_entry()])],
                        _clean_env(f"postgresql+pg8000://user:{CANARY}@db.example.com/app"))
    assert r.returncode == cli.EXIT_DB_FAILURE
    assert "'pg8000' is not installed" in r.stderr and "requirements.txt" in r.stderr
    _no_leak(r, CANARY, "db.example.com")


def test_file_errors_do_not_depend_on_database_configuration(tmp_path):
    bad = _write(tmp_path, "[{broken", raw=True)
    r = _cli_subprocess([bad], _clean_env())          # no DATABASE_URL at all
    assert r.returncode == cli.EXIT_BAD_FILE and "malformed JSON" in r.stderr
    _no_leak(r)


def test_connection_failure_is_sanitized_exit_4(tmp_path):
    pytest.importorskip("psycopg2")
    url = f"postgresql+psycopg2://appuser:{CANARY}@127.0.0.1:1/placement_secret_db"
    for flags in ([], ["--apply"]):
        r = _cli_subprocess([_write(tmp_path, [_entry()]), *flags], _clean_env(url))
        assert r.returncode == cli.EXIT_DB_FAILURE
        assert "database failure (OperationalError" in r.stderr
        _no_leak(r, CANARY, "appuser", "127.0.0.1", "placement_secret_db")


# --- runtime database errors: sanitized, rolled back --------------------
def test_database_error_reports_sqlstate_but_no_driver_text(tmp_path, db_session, monkeypatch):
    class FakeOrig(Exception):
        pgcode = "55P03"
    def failing_commit(self):
        raise OperationalError("COMMIT", {}, FakeOrig(f"lock failed for host {CANARY}"))
    monkeypatch.setattr(Session, "commit", failing_commit)
    code, out, err = _run([_write(tmp_path, [_entry()]), "--apply"])
    assert code == cli.EXIT_DB_FAILURE
    assert "OperationalError, SQLSTATE 55P03" in err and "rolled back" in err
    assert CANARY not in out + err
    monkeypatch.undo()
    assert _count(db_session) == 0


def test_unexpected_exception_is_sanitized_and_rolled_back(tmp_path, db_session, monkeypatch):
    def boom(self):
        raise RuntimeError(f"detail {CANARY}")
    monkeypatch.setattr(Session, "commit", boom)
    code, out, err = _run([_write(tmp_path, [_entry()]), "--apply"])
    assert code == cli.EXIT_DB_FAILURE
    assert "unexpected failure (RuntimeError)" in err and CANARY not in out + err
    monkeypatch.undo()
    assert _count(db_session) == 0


def test_non_sqlstate_garbage_is_never_echoed(tmp_path, monkeypatch):
    class FakeOrig(Exception):
        pgcode = f"{CANARY}"            # not a valid 5-char SQLSTATE
    def failing_commit(self):
        raise OperationalError("COMMIT", {}, FakeOrig("x"))
    monkeypatch.setattr(Session, "commit", failing_commit)
    code, out, err = _run([_write(tmp_path, [_entry()]), "--apply"])
    assert code == cli.EXIT_DB_FAILURE and CANARY not in out + err


# --- preflight: question_bank must have every model column --------------
def _make_legacy_question_bank(db_session):
    """question_bank as it looked before migration 0005 (no topic), and
    one other table removed so we can prove create_all did not run."""
    db_session.execute(text("DROP TABLE question_bank"))
    db_session.execute(text("DROP TABLE weakness_signals"))
    db_session.execute(text(
        "CREATE TABLE question_bank (id INTEGER PRIMARY KEY, role VARCHAR, "
        "difficulty VARCHAR, question_text TEXT NOT NULL, expected_keywords TEXT)"))
    db_session.commit()


@pytest.mark.parametrize("flags", [[], ["--apply"]])
def test_preflight_missing_topic_column_stops_before_any_write(tmp_path, db_session, flags):
    _make_legacy_question_bank(db_session)
    code, out, err = _run([_write(tmp_path, [_entry()]), *flags])
    assert code == cli.EXIT_DB_FAILURE
    assert "missing required column(s): topic" in err
    assert "0005_question_bank_topic.sql" in err and "does not run migrations" in err
    assert db_session.execute(text("SELECT COUNT(*) FROM question_bank")).scalar() == 0
    cols = [r[1] for r in db_session.execute(text("PRAGMA table_info(question_bank)"))]
    assert "topic" not in cols                       # no migration was run
    tables = [r[0] for r in db_session.execute(text(
        "SELECT name FROM sqlite_master WHERE type='table'"))]
    assert "weakness_signals" not in tables          # create_all did NOT run


def test_preflight_passes_on_complete_table_and_behavior_is_unchanged(tmp_path, db_session):
    code, out, _ = _run([_write(tmp_path, [_entry()])])             # dry-run
    assert code == 0 and "Would create: 1" in out and _count(db_session) == 0
    code, out, _ = _run([_write(tmp_path, [_entry()]), "--apply"])
    assert code == 0 and "Created: 1" in out and _count(db_session) == 1
