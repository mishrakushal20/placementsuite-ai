"""
Question Engine Phase 3 — Structured QuestionBank Topic Metadata.

Covers the one thing Phase 3 actually changes: QuestionBank.topic
(structured, nullable, explicitly assigned) becomes the authoritative
source for QuestionCandidate.topic, replacing the Phase 1/2 behavior of
re-deriving a candidate's topic from question_text via
resolve_conservative_topic(). QuestionSelectionPolicy itself is
unmodified (it already only ever compared opaque topic strings) and is
not re-tested here beyond what's needed to prove the new topic source
flows through it correctly -- see test_question_selection_policy.py for
the policy's own full test suite.
"""

import pytest

from db import models as db_models
from services.interview_engine import InterviewEngine, TransitionType
from services.question_selection_policy import (
    QuestionSelectionPolicy,
    QuestionSelectionContext,
    QuestionCandidate,
    SelectionStrategy,
)
from services.weakness_classifier import resolve_conservative_topic
from tests.conftest import seed_questions
from tests.test_interview_engine import _make_user
import services.interview_engine as ie_module
from tests.test_question_engine_phase2 import (
    _seed_weak_topic_signals,
    _seed_starter_question,
    _run_start_and_strong_answer,
    _STRONG_ANSWER,
)


# ---------------------------------------------------------------------------
# 1. QuestionBank.topic can be NULL
# ---------------------------------------------------------------------------
def test_question_bank_topic_can_be_null(db_session):
    rows = seed_questions(db_session, questions=[("Any question text.", "any,keywords")])
    db_session.refresh(rows[0])
    assert rows[0].topic is None


# ---------------------------------------------------------------------------
# 2. Existing rows remain valid
# ---------------------------------------------------------------------------
def test_existing_rows_without_topic_remain_valid(db_session):
    """A row seeded exactly the way every pre-Phase-3 test already
    seeds one (2-tuple, no topic argument) must still insert cleanly,
    be fully queryable, and behave exactly as it did before -- the new
    column must not be a breaking, required field."""
    rows = seed_questions(db_session, role="backend", difficulty="easy", questions=[
        ("Explain how Python functions work.", "python,function,def,return"),
    ])
    fetched = db_session.query(db_models.QuestionBank).get(rows[0].id)
    assert fetched is not None
    assert fetched.question_text == "Explain how Python functions work."
    assert fetched.expected_keywords == "python,function,def,return"
    assert fetched.topic is None


# ---------------------------------------------------------------------------
# 3. Structured topic is used when present
# ---------------------------------------------------------------------------
def test_structured_topic_is_authoritative_over_question_text(db_session):
    """A row explicitly labeled topic='SQL' whose text would resolve to
    something else (or nothing) under the old keyword resolver must
    still surface as 'SQL' in candidate gathering -- proving the
    structured column, not the text, drives QuestionCandidate.topic."""
    seed_questions(db_session, role="backend", difficulty="easy", questions=[
        ("Describe a generic engineering practice.", "practice,engineering", "SQL"),
    ])
    # Confirm the text itself would NOT have resolved to "SQL" under the
    # old keyword rule -- this is specifically testing that the
    # structured column, not a lucky text match, is what's authoritative.
    assert resolve_conservative_topic("Describe a generic engineering practice.") is None

    engine = InterviewEngine(db_session)
    candidates = engine._eligible_question_candidates("backend", "easy")
    assert len(candidates) == 1
    assert candidates[0].topic == "SQL"


# ---------------------------------------------------------------------------
# 4. NULL topic remains unknown (never re-derived from text)
# ---------------------------------------------------------------------------
def test_null_structured_topic_is_never_backfilled_from_question_text(db_session):
    """A row with topic=NULL but text that WOULD resolve under the old
    keyword rule (e.g. contains "python") must still surface as
    topic=None in candidate gathering -- Phase 3 does not fall back to
    resolve_conservative_topic() for QuestionBank rows any more."""
    seed_questions(db_session, role="backend", difficulty="easy", questions=[
        ("Explain python decorators in depth.", "python,decorator"),  # topic omitted -> NULL
    ])
    # Sanity check: the OLD rule, if it were still consulted, would say "Python".
    assert resolve_conservative_topic("Explain python decorators in depth.") == "Python"

    engine = InterviewEngine(db_session)
    candidates = engine._eligible_question_candidates("backend", "easy")
    assert len(candidates) == 1
    assert candidates[0].topic is None  # NOT "Python" -- no silent re-derivation


# ---------------------------------------------------------------------------
# 5. No "General" fallback, ever
# ---------------------------------------------------------------------------
def test_no_general_fallback_for_unclassified_rows(db_session):
    seed_questions(db_session, role="backend", difficulty="easy", questions=[
        ("Describe a totally unrelated topic.", "unrelated,keywords"),
    ])
    engine = InterviewEngine(db_session)
    candidates = engine._eligible_question_candidates("backend", "easy")
    assert candidates[0].topic is None
    assert candidates[0].topic != "General"


# ---------------------------------------------------------------------------
# 6. Preferred topic matches exact QuestionBank.topic
# ---------------------------------------------------------------------------
def test_preferred_topic_matches_exact_structured_topic(db_session):
    seed_questions(db_session, role="backend", difficulty="easy", questions=[
        ("Question about relational databases.", "db,query", "SQL"),
        ("Question about general programming.", "general,programming", "Python"),
    ])
    engine = InterviewEngine(db_session)
    candidates = engine._eligible_question_candidates("backend", "easy")

    policy = QuestionSelectionPolicy()
    context = QuestionSelectionContext(
        session_id=1, role="backend", stage="intro", current_difficulty="easy",
        preferred_topic="Python",
    )
    decision = policy.select(context, candidates)
    assert decision.strategy == SelectionStrategy.TOPIC_MATCHED
    selected = next(c for c in candidates if c.id == decision.selected_question_id)
    assert selected.topic == "Python"


# ---------------------------------------------------------------------------
# 7. Mismatched topics do not match (no fuzzy matching)
# ---------------------------------------------------------------------------
def test_mismatched_structured_topics_never_fuzzy_match(db_session):
    """preferred_topic='Machine Learning' must not match a candidate
    whose topic is merely similar/related text ('ML', 'Machine
    learning basics', etc.) -- only an EXACT string match counts.

    QuestionCandidate objects are built directly here (bypassing
    seed_questions()/the database) specifically BECAUSE, as of Question
    Engine Phase 4, 'ML' and 'Machine learning basics' are no longer
    even persistable QuestionBank.topic values -- the authoring
    contract's taxonomy validation rejects them outright (see
    test_question_engine_phase4.py). This test is about
    QuestionSelectionPolicy.select()'s own string-comparison behavior
    (it has no idea what a 'valid' topic is -- see
    services/question_selection_policy.py), not about what Phase 4
    allows into the database, so it exercises the policy directly with
    hypothetical near-miss values exactly like test_question_selection_policy.py's
    own pure-policy tests do."""
    candidates = [
        QuestionCandidate(id=1, question_text="Question one.", expected_keywords="k1",
                           difficulty="easy", topic="ML"),  # deliberately NOT the exact taxonomy label
        QuestionCandidate(id=2, question_text="Question two.", expected_keywords="k2",
                           difficulty="easy", topic="Machine learning basics"),  # deliberately not exact
        QuestionCandidate(id=3, question_text="Question three.", expected_keywords="k3",
                           difficulty="easy", topic=None),
    ]

    policy = QuestionSelectionPolicy()
    context = QuestionSelectionContext(
        session_id=1, role="backend", stage="intro", current_difficulty="easy",
        preferred_topic="Machine Learning",
    )
    decision = policy.select(context, candidates)
    # No exact match exists -> falls back to ordinary difficulty-only
    # selection, never a near-miss "fuzzy" match.
    assert decision.strategy == SelectionStrategy.DIFFICULTY_ONLY
    assert "falling back" in " ".join(decision.evidence).lower()


# ---------------------------------------------------------------------------
# 8. Old keyword resolver cannot override an explicit structured topic
# ---------------------------------------------------------------------------
def test_old_resolver_cannot_override_explicit_structured_topic(db_session):
    """A row explicitly labeled topic='Machine Learning' whose TEXT
    contains a different keyword ("sql") must still surface as
    'Machine Learning' -- the structured value wins outright; there is
    no blending or re-checking against the text-based resolver."""
    seed_questions(db_session, role="backend", difficulty="easy", questions=[
        ("How would you use sql within a machine learning pipeline?", "sql,ml", "Machine Learning"),
    ])
    # Sanity check: the old resolver's precedence (python, then sql,
    # then "machine learning") would have said "SQL" for this text,
    # since "sql" appears and is checked before "machine learning".
    assert resolve_conservative_topic(
        "How would you use sql within a machine learning pipeline?"
    ) == "SQL"

    engine = InterviewEngine(db_session)
    candidates = engine._eligible_question_candidates("backend", "easy")
    assert candidates[0].topic == "Machine Learning"  # structured value wins, not "SQL"


# ---------------------------------------------------------------------------
# 9. Weakness-aware selection works with structured topics
# ---------------------------------------------------------------------------
def test_weakness_aware_selection_uses_structured_topic(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p3-structured-weak@example.com")
    _seed_starter_question(db_session)
    for difficulty in ("easy", "medium", "hard"):
        seed_questions(db_session, role="backend", difficulty=difficulty, questions=[
            ("What is a SQL JOIN?", "sql,join,table,query"),  # topic NULL, lower id
        ])
        seed_questions(db_session, role="backend", difficulty=difficulty, questions=[
            # Deliberately topic-ambiguous TEXT, but explicit structured topic.
            ("Describe your approach to code review.", "code,review", "Python"),
        ])
    _seed_weak_topic_signals(db_session, user, "Python", count=2)

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)

    selected_row = (
        db_session.query(db_models.QuestionBank)
        .filter_by(question_text=result.next_question_text, difficulty=result.next_question_difficulty)
        .first()
    )
    assert selected_row.topic == "Python"
    assert "weakness-preferred topic 'Python' matched" in result.reason


# ---------------------------------------------------------------------------
# 10. Weakness-aware selection safely falls back when topic is NULL
# ---------------------------------------------------------------------------
def test_weakness_aware_selection_falls_back_when_no_structured_topic_matches(db_session, monkeypatch):
    """Even with "python" literally in the text, a candidate with
    topic=NULL must not be matched against preferred_topic='Python' --
    confirming Phase 3 removed the keyword-based fallback that Phase
    1/2 relied on, end-to-end through InterviewEngine."""
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p3-null-fallback@example.com")
    _seed_starter_question(db_session)
    for difficulty in ("easy", "medium", "hard"):
        seed_questions(db_session, role="backend", difficulty=difficulty, questions=[
            ("What is a SQL JOIN?", "sql,join,table,query"),
        ])
        seed_questions(db_session, role="backend", difficulty=difficulty, questions=[
            ("Explain python decorators in depth.", "python,decorator"),  # topic NULL
        ])
    _seed_weak_topic_signals(db_session, user, "Python", count=2)

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)

    assert result.transition_type == TransitionType.NEXT_QUESTION
    assert "had no eligible match, fell back" in result.reason


# ---------------------------------------------------------------------------
# 11. Deterministic selection remains deterministic
# ---------------------------------------------------------------------------
def test_structured_topic_selection_is_deterministic(db_session):
    seed_questions(db_session, role="backend", difficulty="easy", questions=[
        ("Question A.", "a", "SQL"),
        ("Question B.", "b", "SQL"),
        ("Question C.", "c", "SQL"),
    ])
    engine = InterviewEngine(db_session)
    candidates = engine._eligible_question_candidates("backend", "easy")

    policy = QuestionSelectionPolicy()
    context = QuestionSelectionContext(
        session_id=1, role="backend", stage="intro", current_difficulty="easy",
        preferred_topic="SQL",
    )
    first = policy.select(context, candidates)
    second = policy.select(context, candidates)
    assert first.selected_question_id == second.selected_question_id
    assert first.selected_question_id == min(c.id for c in candidates)


# ---------------------------------------------------------------------------
# 12. Already-asked questions remain excluded (with structured topics)
# ---------------------------------------------------------------------------
def test_already_asked_exclusion_still_works_with_structured_topics(db_session):
    seed_questions(db_session, role="backend", difficulty="easy", questions=[
        ("Question A.", "a", "SQL"),
        ("Question B.", "b", "SQL"),
    ])
    engine = InterviewEngine(db_session)
    candidates = engine._eligible_question_candidates("backend", "easy")

    policy = QuestionSelectionPolicy()
    context = QuestionSelectionContext(
        session_id=1, role="backend", stage="intro", current_difficulty="easy",
        preferred_topic="SQL", asked_question_texts=["Question A."],
    )
    decision = policy.select(context, candidates)
    selected = next(c for c in candidates if c.id == decision.selected_question_id)
    assert selected.question_text == "Question B."


# ---------------------------------------------------------------------------
# 13. Difficulty constraints remain enforced
# ---------------------------------------------------------------------------
def test_difficulty_filtering_still_enforced_with_structured_topics(db_session):
    seed_questions(db_session, role="backend", difficulty="easy", questions=[
        ("Easy SQL question.", "sql", "SQL"),
    ])
    seed_questions(db_session, role="backend", difficulty="hard", questions=[
        ("Hard SQL question.", "sql", "SQL"),
    ])
    engine = InterviewEngine(db_session)
    easy_candidates = engine._eligible_question_candidates("backend", "easy")
    hard_candidates = engine._eligible_question_candidates("backend", "hard")

    assert len(easy_candidates) == 1
    assert easy_candidates[0].question_text == "Easy SQL question."
    assert len(hard_candidates) == 1
    assert hard_candidates[0].question_text == "Hard SQL question."
    # A structured topic never reaches across the difficulty boundary --
    # each difficulty's eligible pool only ever contains that
    # difficulty's own QuestionBank rows.
    assert easy_candidates[0].id != hard_candidates[0].id


# ---------------------------------------------------------------------------
# 14. Cross-user/session isolation
# ---------------------------------------------------------------------------
def test_structured_topic_preference_cross_user_isolation(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user_a = _make_user(db_session, "p3-iso-a@example.com")
    user_b = _make_user(db_session, "p3-iso-b@example.com")
    _seed_starter_question(db_session)
    for difficulty in ("easy", "medium", "hard"):
        seed_questions(db_session, role="backend", difficulty=difficulty, questions=[
            ("What is a SQL JOIN?", "sql,join,table,query"),
        ])
        seed_questions(db_session, role="backend", difficulty=difficulty, questions=[
            ("Describe your approach to code review.", "code,review", "Python"),
        ])
    _seed_weak_topic_signals(db_session, user_a, "Python", count=2)  # only user_a

    engine = InterviewEngine(db_session)
    result_a = _run_start_and_strong_answer(engine, user_a)
    result_b = _run_start_and_strong_answer(engine, user_b)

    row_a = db_session.query(db_models.QuestionBank).filter_by(
        question_text=result_a.next_question_text, difficulty=result_a.next_question_difficulty
    ).first()
    row_b = db_session.query(db_models.QuestionBank).filter_by(
        question_text=result_b.next_question_text, difficulty=result_b.next_question_difficulty
    ).first()
    assert row_a.topic == "Python"
    assert row_b.topic != "Python"


# ---------------------------------------------------------------------------
# 15. Full existing test suite staying green is verified by running the
# whole suite 3 consecutive times (see milestone report), not asserted
# inside a single test here.
# ---------------------------------------------------------------------------
