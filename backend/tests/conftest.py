"""
Shared pytest fixtures for the Phase 0/1 test suite.

Two deliberate infrastructure choices, both explained inline below:

1. We run tests against SQLite, not the production Postgres, so the
   suite has no external dependency. The app code itself is
   database-agnostic (plain SQLAlchemy ORM, no Postgres-only SQL), and
   the one place that could behave differently across databases (the
   atomic "claim" update used to guard against duplicate/concurrent
   answers) is written using a pattern that is safe on both engines —
   see the comment in routes/interview_routes.py.

2. We replace `services.ai_service` with a lightweight, deterministic
   stand-in *before* any application module is imported. The real
   module loads a sentence-transformers model from the network at
   import time, which is unnecessary and unreliable for a test suite
   that is only exercising the interview state machine, not the
   embedding model. Production code is untouched — this only affects
   what gets imported inside the test process.
"""

import os
import sys
import types

import pytest
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# 1. Environment, set BEFORE importing any app module (core.config reads
#    these eagerly at import time).
# ---------------------------------------------------------------------------
TEST_DB_PATH = os.path.join(os.path.dirname(__file__), "test_placementsuite.db")

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH}"
os.environ["JWT_SECRET_KEY"] = "test-only-secret-not-used-anywhere-real"
os.environ["JWT_ALGORITHM"] = "HS256"
os.environ["JWT_EXPIRE_MINUTES"] = "30"
os.environ["ALLOWED_ORIGINS"] = "http://localhost:3000"
os.environ["ENABLE_WEAK_TOPIC_ROUTING"] = "false"
os.environ["ENABLE_WEAKNESS_AWARE_SELECTION"] = "false"

# ---------------------------------------------------------------------------
# 2. Fake services.ai_service, installed into sys.modules before anything
#    imports it. Similarity = word-overlap ratio (Jaccard on lowercase
#    tokens) — simple, deterministic, and good enough to make "clearly
#    strong" vs "clearly weak" answers score apart in tests without
#    downloading a real embedding model.
# ---------------------------------------------------------------------------
def _fake_get_similarity_score(answer: str, expected: str) -> float:
    a_words = set(answer.lower().split())
    e_words = set(w.strip() for w in expected.lower().replace(",", " ").split())
    e_words.discard("")
    if not e_words:
        return 0.0
    overlap = a_words & e_words
    return len(overlap) / len(e_words)


_fake_ai_service = types.ModuleType("services.ai_service")
_fake_ai_service.get_similarity_score = _fake_get_similarity_score
sys.modules["services.ai_service"] = _fake_ai_service


# ---------------------------------------------------------------------------
# Now it's safe to import app code.
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db.database import Base, engine, SessionLocal  # noqa: E402
from db import models as db_models  # noqa: E402
import main as app_main  # noqa: E402
from services.question_bank_authoring import (  # noqa: E402
    QuestionBankItem,
    import_questions,
)


@pytest.fixture(autouse=True)
def fresh_database():
    """Drop and recreate every table before each test, so tests never
    leak state into each other regardless of execution order."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    return TestClient(app_main.app)


@pytest.fixture
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def register_and_login(client: TestClient, email: str, password: str = "correcthorsebatterystaple", name: str = "Test User"):
    """Registers a user (ignoring 'already exists') and returns a bearer
    Authorization header string for them."""
    client.post("/register", json={"name": name, "email": email, "password": password})
    res = client.post("/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    token = res.json()["access_token"]
    return f"Bearer {token}"


def seed_questions(db_session, role="backend", difficulty="easy", questions=None):
    """Insert QuestionBank rows. `questions` is a list of either
    (question_text, expected_keywords) tuples (topic left NULL, the
    default/implicit behavior every pre-Phase-3 test still relies on)
    or (question_text, expected_keywords, topic) 3-tuples, for tests
    that need to seed structured topic metadata (Question Engine
    Phase 3) directly rather than relying on keyword resolution.

    Question Engine Phase 4: this now routes through
    services.question_bank_authoring.import_questions() -- the exact
    same field validation and exact-duplicate detection real authoring
    uses -- rather than constructing QuestionBank rows directly. This
    is deliberate: a test helper that bypassed validation could let a
    test accidentally seed something the real system would reject
    (bad difficulty, unsupported topic, empty text) without anyone
    noticing. If that ever happens here, it raises immediately with a
    clear message naming exactly which item and why, rather than
    silently seeding bad data or silently skipping it."""
    if questions is None:
        questions = [
            ("Explain how Python functions work.", "python,function,def,return"),
            ("What is a SQL JOIN?", "sql,join,table,query"),
            ("What is an API endpoint?", "api,endpoint,request,response"),
        ]
    items = []
    for item in questions:
        text, keywords, topic = (*item, None)[:3] if len(item) == 2 else item
        items.append(QuestionBankItem(
            question_text=text, role=role, difficulty=difficulty,
            expected_keywords=keywords, topic=topic,
        ))

    report = import_questions(db_session, items, dry_run=False)

    if report.rejected:
        details = "; ".join(
            f"{r.item.question_text!r}: {r.errors}" for r in report.rejected
        )
        raise AssertionError(f"seed_questions(): invalid QuestionBank data — {details}")
    if report.skipped_duplicates:
        details = "; ".join(
            f"{r.item.question_text!r} at role={r.item.role!r} "
            f"difficulty={r.item.difficulty!r} (existing id={r.existing_id})"
            for r in report.skipped_duplicates
        )
        raise AssertionError(
            f"seed_questions(): attempted to seed an exact (role, difficulty, "
            f"question_text) duplicate — {details}"
        )

    return [r.created_row for r in report.created]


def start_interview(client, auth_header, role="backend", company="google", difficulty="easy"):
    res = client.post(
        "/interview/start",
        json={"role": role, "company": company, "difficulty": difficulty},
        headers={"Authorization": auth_header},
    )
    return res
