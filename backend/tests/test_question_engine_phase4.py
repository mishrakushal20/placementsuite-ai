"""
Question Engine Phase 4 — QuestionBank Authoring & Validation Foundation.

Covers services/question_bank_authoring.py (the input contract,
field validation, duplicate detection, and the dry-run-capable import
mechanism) and services/topic_taxonomy.py (the centralized taxonomy).
Does not re-test QuestionSelectionPolicy's own selection logic (see
test_question_selection_policy.py) or InterviewEngine's transition
behavior (see test_interview_engine.py) -- this file is scoped to
authoring/validation only, exactly like the milestone it covers.
"""

import pytest

from db import models as db_models
from services.question_bank_authoring import (
    QuestionBankItem,
    ValidationResult,
    validate_question_bank_item,
    find_duplicate,
    import_questions,
    SUPPORTED_DIFFICULTIES,
)
from services.topic_taxonomy import (
    SUPPORTED_TOPICS,
    TOPIC_PYTHON,
    TOPIC_SQL,
    TOPIC_MACHINE_LEARNING,
    is_supported_topic,
)
from services.weakness_classifier import resolve_conservative_topic
from tests.conftest import seed_questions


def _item(**overrides):
    defaults = dict(
        question_text="A valid question text.",
        role="backend",
        difficulty="easy",
        expected_keywords="k1,k2",
        topic=None,
    )
    defaults.update(overrides)
    return QuestionBankItem(**defaults)


# ---------------------------------------------------------------------------
# 1. Valid QuestionBank item accepted
# ---------------------------------------------------------------------------
def test_valid_item_is_accepted(db_session):
    result = validate_question_bank_item(_item())
    assert result.ok
    assert result.errors == []
    assert bool(result) is True


# ---------------------------------------------------------------------------
# 2. Empty question rejected
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_text", ["", "   ", "\t\n", None])
def test_empty_or_whitespace_question_text_rejected(bad_text):
    result = validate_question_bank_item(_item(question_text=bad_text))
    assert not result.ok
    assert any("question_text" in e for e in result.errors)


# ---------------------------------------------------------------------------
# 3. Unsupported difficulty rejected
# ---------------------------------------------------------------------------
def test_unsupported_difficulty_rejected():
    result = validate_question_bank_item(_item(difficulty="nightmare"))
    assert not result.ok
    assert any("difficulty" in e for e in result.errors)


def test_difficulty_is_not_silently_coerced():
    """'Easy' (wrong case) or 'EASY' must be rejected outright, never
    silently lowercased/fixed for the caller."""
    result = validate_question_bank_item(_item(difficulty="Easy"))
    assert not result.ok


def test_expert_difficulty_not_yet_accepted():
    """DifficultyLevel.EXPERT is reserved but not emitted by any
    current selection code -- authoring must not get ahead of
    selection by accepting it."""
    result = validate_question_bank_item(_item(difficulty="expert"))
    assert not result.ok


def test_all_three_real_difficulties_accepted():
    for difficulty in ("easy", "medium", "hard"):
        result = validate_question_bank_item(_item(difficulty=difficulty))
        assert result.ok, f"{difficulty} should be valid: {result.errors}"
    assert SUPPORTED_DIFFICULTIES == {"easy", "medium", "hard"}


# ---------------------------------------------------------------------------
# 4. Unsupported topic rejected
# ---------------------------------------------------------------------------
def test_unsupported_topic_rejected():
    result = validate_question_bank_item(_item(topic="Rust"))
    assert not result.ok
    assert any("topic" in e for e in result.errors)


def test_topic_never_silently_mapped_to_general():
    result = validate_question_bank_item(_item(topic="Unrelated Thing"))
    assert not result.ok
    assert all("General" not in e or "never" in e for e in result.errors)
    # The item itself is never mutated into something with topic="General".
    item = _item(topic="Unrelated Thing")
    validate_question_bank_item(item)
    assert item.topic == "Unrelated Thing"


# ---------------------------------------------------------------------------
# 5. NULL topic handled correctly
# ---------------------------------------------------------------------------
def test_null_topic_is_valid():
    result = validate_question_bank_item(_item(topic=None))
    assert result.ok


def test_all_three_taxonomy_topics_accepted():
    for topic in (TOPIC_PYTHON, TOPIC_SQL, TOPIC_MACHINE_LEARNING):
        result = validate_question_bank_item(_item(topic=topic))
        assert result.ok, f"{topic} should be valid: {result.errors}"


# ---------------------------------------------------------------------------
# 6. Invalid expected_keywords rejected
# ---------------------------------------------------------------------------
def test_expected_keywords_none_is_valid():
    assert validate_question_bank_item(_item(expected_keywords=None)).ok


def test_expected_keywords_with_real_tokens_is_valid():
    assert validate_question_bank_item(_item(expected_keywords="a,b,c")).ok


@pytest.mark.parametrize("bad_keywords", [",", ",,,", "   ", " , , "])
def test_expected_keywords_with_no_usable_tokens_rejected(bad_keywords):
    result = validate_question_bank_item(_item(expected_keywords=bad_keywords))
    assert not result.ok
    assert any("expected_keywords" in e for e in result.errors)


# ---------------------------------------------------------------------------
# 7. Invalid role rejected
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_role", ["", "   ", None])
def test_empty_or_whitespace_role_rejected(bad_role):
    result = validate_question_bank_item(_item(role=bad_role))
    assert not result.ok
    assert any("role" in e for e in result.errors)


def test_free_text_role_is_accepted():
    """role has no controlled vocabulary (see
    docs/QUESTION_ENGINE_PHASE4_AUDIT.md) -- any non-empty string is
    valid, matching the system's actual existing semantics."""
    result = validate_question_bank_item(_item(role="some arbitrary role title"))
    assert result.ok


# ---------------------------------------------------------------------------
# 8. Exact duplicate detected
# ---------------------------------------------------------------------------
def test_exact_duplicate_is_detected(db_session):
    seed_questions(db_session, role="backend", difficulty="easy",
                    questions=[("A unique question.", "k1")])
    duplicate_id = find_duplicate(db_session, _item(
        question_text="A unique question.", role="backend", difficulty="easy",
    ))
    assert duplicate_id is not None


def test_same_text_different_difficulty_is_not_a_duplicate(db_session):
    """An existing, legitimate pattern (see the Phase 4 audit) --
    identical text at a different difficulty is a different
    selectable pool, not a duplicate."""
    seed_questions(db_session, role="backend", difficulty="easy",
                    questions=[("Same text, different tier.", "k1")])
    duplicate_id = find_duplicate(db_session, _item(
        question_text="Same text, different tier.", role="backend", difficulty="hard",
    ))
    assert duplicate_id is None


def test_same_text_different_role_is_not_a_duplicate(db_session):
    seed_questions(db_session, role="backend", difficulty="easy",
                    questions=[("Same text, different role.", "k1")])
    duplicate_id = find_duplicate(db_session, _item(
        question_text="Same text, different role.", role="frontend", difficulty="easy",
    ))
    assert duplicate_id is None


# ---------------------------------------------------------------------------
# 9. Duplicate does not overwrite existing row
# ---------------------------------------------------------------------------
def test_duplicate_import_does_not_overwrite_existing_row(db_session):
    seed_questions(db_session, role="backend", difficulty="easy",
                    questions=[("Original question.", "original,keywords")])
    before = db_session.query(db_models.QuestionBank).filter_by(
        question_text="Original question.",
    ).one()

    report = import_questions(db_session, [
        _item(question_text="Original question.", role="backend",
              difficulty="easy", expected_keywords="DIFFERENT,keywords"),
    ])

    assert len(report.skipped_duplicates) == 1
    assert report.created == []

    after = db_session.query(db_models.QuestionBank).filter_by(
        question_text="Original question.",
    ).one()
    assert after.id == before.id
    assert after.expected_keywords == "original,keywords"  # untouched


def test_duplicate_row_is_never_deleted(db_session):
    seed_questions(db_session, role="backend", difficulty="easy",
                    questions=[("Never deleted.", "k1")])
    count_before = db_session.query(db_models.QuestionBank).count()
    import_questions(db_session, [_item(question_text="Never deleted.", role="backend", difficulty="easy")])
    count_after = db_session.query(db_models.QuestionBank).count()
    assert count_after == count_before


# ---------------------------------------------------------------------------
# 10. Deterministic seed/import behavior
# ---------------------------------------------------------------------------
def test_import_is_deterministic_across_repeated_calls(db_session):
    items = [_item(question_text="Deterministic Q1."), _item(question_text="Deterministic Q2.")]
    report1 = import_questions(db_session, items)
    assert [r.outcome for r in report1.results] == ["created", "created"]

    # Importing the exact same items again must deterministically skip
    # both as duplicates -- never recreate, never error unpredictably.
    report2 = import_questions(db_session, items)
    assert [r.outcome for r in report2.results] == ["skipped_duplicate", "skipped_duplicate"]


def test_in_batch_duplicates_are_also_caught(db_session):
    """Two identical items in the SAME import call must not both be
    created -- the first is created, the second is caught as a
    duplicate against the first, even though nothing was in the
    database beforehand."""
    items = [_item(question_text="Batch dup."), _item(question_text="Batch dup.")]
    report = import_questions(db_session, items)
    assert [r.outcome for r in report.results] == ["created", "skipped_duplicate"]
    assert db_session.query(db_models.QuestionBank).filter_by(question_text="Batch dup.").count() == 1


def test_rejected_item_does_not_abort_the_whole_batch(db_session):
    items = [
        _item(question_text="Good question one."),
        _item(question_text=""),  # invalid
        _item(question_text="Good question two."),
    ]
    report = import_questions(db_session, items)
    assert [r.outcome for r in report.results] == ["created", "rejected", "created"]
    assert len(report.created) == 2
    assert len(report.rejected) == 1


# ---------------------------------------------------------------------------
# 11. Dry-run makes no DB changes
# ---------------------------------------------------------------------------
def test_dry_run_creates_no_rows(db_session):
    count_before = db_session.query(db_models.QuestionBank).count()
    report = import_questions(db_session, [
        _item(question_text="Dry run question one."),
        _item(question_text="Dry run question two."),
    ], dry_run=True)

    assert report.dry_run is True
    assert len(report.created) == 2
    assert all(r.created_id is None for r in report.created)
    assert all(r.created_row is None for r in report.created)

    count_after = db_session.query(db_models.QuestionBank).count()
    assert count_after == count_before
    assert db_session.query(db_models.QuestionBank).filter_by(
        question_text="Dry run question one.",
    ).first() is None


def test_dry_run_still_reports_what_would_happen(db_session):
    seed_questions(db_session, role="backend", difficulty="easy",
                    questions=[("Existing one.", "k1")])
    report = import_questions(db_session, [
        _item(question_text="Existing one.", role="backend", difficulty="easy"),  # would be a duplicate
        _item(question_text=""),  # would be rejected
        _item(question_text="Brand new one."),  # would be created
    ], dry_run=True)

    outcomes = [r.outcome for r in report.results]
    assert outcomes == ["skipped_duplicate", "rejected", "created"]
    # Still zero actual database changes despite reporting all three outcomes.
    assert db_session.query(db_models.QuestionBank).filter_by(question_text="Brand new one.").first() is None


# ---------------------------------------------------------------------------
# 12. Structured taxonomy is the single source of truth
# ---------------------------------------------------------------------------
def test_taxonomy_module_is_what_validation_uses():
    assert is_supported_topic(TOPIC_PYTHON)
    assert is_supported_topic(TOPIC_SQL)
    assert is_supported_topic(TOPIC_MACHINE_LEARNING)
    assert not is_supported_topic("General")
    assert not is_supported_topic("python")  # case-sensitive, not fuzzy
    assert SUPPORTED_TOPICS == {TOPIC_PYTHON, TOPIC_SQL, TOPIC_MACHINE_LEARNING}


def test_resolve_conservative_topic_only_ever_returns_taxonomy_members_or_none():
    """weakness_classifier.resolve_conservative_topic() was repointed
    at services.topic_taxonomy in this milestone -- confirm every
    non-None value it can produce is a real taxonomy member, proving
    it's drawing from the same source rather than a second, possibly
    drifted, copy of the same three strings."""
    samples = [
        "Explain python decorators.",
        "What is a sql join?",
        "Describe a machine learning pipeline.",
        "Something entirely unrelated.",
    ]
    for text in samples:
        topic = resolve_conservative_topic(text)
        assert topic is None or topic in SUPPORTED_TOPICS
    assert resolve_conservative_topic("Explain python decorators.") == TOPIC_PYTHON


# ---------------------------------------------------------------------------
# 13/14/15. Existing test seeding, existing interview tests, and
# QuestionSelectionPolicy behavior all remaining green is verified by
# running the full suite (see milestone report), not asserted inside a
# single test here. One quick regression check that the default
# (argument-less) seed_questions() call -- used all over the existing
# suite -- still works unchanged through the new validated path:
# ---------------------------------------------------------------------------
def test_seed_questions_default_call_still_works(db_session):
    rows = seed_questions(db_session)
    assert len(rows) == 3
    assert all(r.id is not None for r in rows)
    assert all(r.topic is None for r in rows)  # unchanged default behavior
