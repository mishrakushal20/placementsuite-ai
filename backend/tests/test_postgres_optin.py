"""OPT-IN PostgreSQL tests for the import CLI. Skipped by default.

Enable by pointing PLACEMENTSUITE_TEST_POSTGRES_URL at a DISPOSABLE
PostgreSQL database (SQLAlchemy form, e.g.
postgresql+psycopg2://user:password@127.0.0.1:5432/scratch_importer).
These tests DROP AND RECREATE application tables in that database, so
the database name must start with 'test', 'scratch' or 'rehearsal' or
every test here is skipped. Never point this at a real database.

The default suite stays hermetic (SQLite only); these exist so the
PostgreSQL-specific behaviour can be re-verified on demand.
"""
import json
import os
import re
import subprocess
import sys

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

URL = os.environ.get("PLACEMENTSUITE_TEST_POSTGRES_URL")
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

pytestmark = pytest.mark.skipif(not URL, reason="PLACEMENTSUITE_TEST_POSTGRES_URL not set")


def _guard():
    name = make_url(URL).database or ""
    if not re.match(r"^(test|scratch|rehearsal)", name):
        pytest.skip("database name must start with test/scratch/rehearsal")


@pytest.fixture
def pg():
    _guard()
    pytest.importorskip("psycopg2")
    from db.database import Base
    import db.models  # noqa: F401  (register tables)
    eng = create_engine(URL)
    with eng.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS question_bank CASCADE"))
    Base.metadata.drop_all(bind=eng)
    yield eng
    Base.metadata.drop_all(bind=eng)
    with eng.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS question_bank CASCADE"))
    eng.dispose()


def _file(tmp_path, items):
    p = tmp_path / "q.json"
    p.write_text(json.dumps(items))
    return str(p)


def _item(i, **o):
    d = {"question_text": f"[PGTEST] Question {i}", "role": "pg-test", "difficulty": "easy"}
    d.update(o)
    return d


def _cli(args, url=URL, extra_env=None):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
    env.update(DATABASE_URL=url, JWT_SECRET_KEY="x", ALLOWED_ORIGINS="http://localhost:3000")
    env.update(extra_env or {})
    return subprocess.run([sys.executable, "-m", "scripts.import_questions_cli", *args],
                          cwd=BACKEND_DIR, env=env, capture_output=True, text=True)


def _count(eng):
    with eng.connect() as c:
        return c.execute(text("select count(*) from question_bank")).scalar()


def test_pg_preflight_missing_topic(pg, tmp_path):
    with pg.begin() as c:
        c.execute(text("create table question_bank (id serial primary key, role varchar, "
                       "difficulty varchar, question_text text not null, expected_keywords text)"))
    f = _file(tmp_path, [_item(1)])
    for flags in ([], ["--apply"]):
        r = _cli([f, *flags])
        assert r.returncode == 4, r.stderr
        assert "missing required column(s): topic" in r.stderr and "0005" in r.stderr
        assert _count(pg) == 0
    with pg.connect() as c:   # create_all did not run, no migration ran
        assert c.execute(text("select to_regclass('public.users')")).scalar() is None
        cols = [r[0] for r in c.execute(text(
            "select column_name from information_schema.columns where table_name='question_bank'"))]
        assert "topic" not in cols


def test_pg_dry_run_apply_and_duplicates(pg, tmp_path):
    f = _file(tmp_path, [_item(1, topic="Python"), _item(2), _item(3, topic="SQL")])
    r = _cli([f])                                  # dry-run on an empty database
    assert r.returncode == 4 and "does not exist" in r.stderr
    r = _cli([f, "--apply"])
    assert r.returncode == 0 and "Created: 3" in r.stdout, r.stderr
    assert _count(pg) == 3
    guard = {"PGOPTIONS": "-c default_transaction_read_only=on"}
    r = _cli([f], extra_env=guard)                 # dry-run under a server-enforced read-only guard
    assert r.returncode == 0 and "Skipped duplicates (already in database or earlier in file): 3" in r.stdout
    assert _count(pg) == 3
    r = _cli([f, "--apply"])
    assert r.returncode == 0 and "Created: 0" in r.stdout and _count(pg) == 3


def test_pg_read_only_guard_forces_rollback_path(pg, tmp_path):
    from db.database import Base
    Base.metadata.create_all(bind=pg)
    r = _cli([_file(tmp_path, [_item(1), _item(2)]), "--apply"],
             extra_env={"PGOPTIONS": "-c default_transaction_read_only=on"})
    assert r.returncode == 4
    assert "SQLSTATE 25006" in r.stderr and "rolled back" in r.stderr
    assert _count(pg) == 0


def test_pg_wrong_password_is_sanitized(pg, tmp_path):
    u = make_url(URL).set(password="definitely-wrong-PW-123")
    r = _cli([_file(tmp_path, [_item(1)])], url=u.render_as_string(hide_password=False))
    if r.returncode == 0:
        pytest.skip("server does not enforce password auth")
    assert r.returncode == 4
    blob = r.stdout + r.stderr
    assert "definitely-wrong-PW-123" not in blob and "Traceback" not in blob
    assert "database failure (OperationalError" in r.stderr


def test_pg_sequence_drift_fails_cleanly_and_rolls_back(pg, tmp_path):
    from db.database import Base
    Base.metadata.create_all(bind=pg)
    with pg.begin() as c:   # explicit ids: the id sequence is NOT advanced
        for i in (1, 2, 3):
            c.execute(text("insert into question_bank (id, role, difficulty, question_text) "
                           "values (:i, 'pg-test', 'easy', :t)"), {"i": i, "t": f"[PGTEST] pre-existing {i}"})
    r = _cli([_file(tmp_path, [_item(10), _item(11)]), "--apply"])
    assert r.returncode == 4
    assert "SQLSTATE 23505" in r.stderr and "rolled back" in r.stderr
    assert _count(pg) == 3
