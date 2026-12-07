"""
InterviewEngine unit tests — call the engine directly, bypassing the
HTTP layer entirely, so these test the state machine itself rather than
FastAPI plumbing (that's what test_phase1_scenarios.py already covers
end-to-end). Covers the 12 scenarios required for the InterviewEngine
milestone.
"""

import threading

import pytest

from db import models as db_models
from db.database import SessionLocal
from services.interview_engine import (
    InterviewEngine,
    TransitionType,
    EngineError,
    EngineErrorCode,
)
from services.question_selection_policy import QuestionSelectionContext
from tests.conftest import seed_questions


def _make_user(db_session, email="engine@example.com"):
    user = db_models.User(name="Engine Test", email=email, password="hashed-not-checked-here")
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


# ---------------------------------------------------------------------------
# 1. Strong answer -> next question
# ---------------------------------------------------------------------------
def test_strong_answer_transitions_to_next_question(db_session):
    user = _make_user(db_session)
    seed_questions(
        db_session,
        role="backend",
        difficulty="easy",
        questions=[
            ("Explain how Python functions work.", "python,function,def,return"),
            ("What is a SQL JOIN?", "sql,join,table,query"),
        ],
    )
    # A strong answer escalates next-question difficulty to "hard".
    seed_questions(
        db_session,
        role="backend",
        difficulty="hard",
        questions=[("Explain database indexing trade-offs.", "index,database,tradeoff")],
    )
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    result = engine.process_answer(
        user, start_result.next_question_id,
        "A python function is defined using def and can return a value; "
        "functions organize code into reusable blocks. Separately, a sql "
        "join combines rows from more than one table using a query based "
        "on a related column between them.",
    )

    assert result.transition_type == TransitionType.NEXT_QUESTION
    assert result.completed is False
    assert result.score >= 5

    # DB: a new primary question exists and current_question advanced
    session = db_session.query(db_models.InterviewSession).get(result.session_id)
    assert session.current_question == 2


# ---------------------------------------------------------------------------
# 2. Weak answer -> follow-up
# ---------------------------------------------------------------------------
def test_weak_answer_transitions_to_followup(db_session):
    user = _make_user(db_session)
    seed_questions(db_session, questions=[("Tell me about python.", "python,decorators")])
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    result = engine.process_answer(
        user, start_result.next_question_id, "I am not fully sure about this",
    )

    assert result.transition_type == TransitionType.FOLLOW_UP
    assert result.follow_up_question_id is not None
    assert result.parent_question_id == start_result.next_question_id

    followup_row = db_session.query(db_models.InterviewQuestion).get(result.follow_up_question_id)
    assert followup_row.is_followup is True
    assert followup_row.parent_question_id == start_result.next_question_id


# ---------------------------------------------------------------------------
# 3. Weak answer + follow-up already used -> next question (no chaining)
# ---------------------------------------------------------------------------
def test_followup_answer_never_chains_into_second_followup(db_session):
    user = _make_user(db_session)
    seed_questions(
        db_session,
        questions=[
            ("Tell me about python.", "python,decorators"),
            ("Tell me about sql.", "sql,joins"),
        ],
    )
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    followup_result = engine.process_answer(
        user, start_result.next_question_id, "I am not fully sure about this",
    )
    assert followup_result.transition_type == TransitionType.FOLLOW_UP

    second_result = engine.process_answer(
        user, followup_result.follow_up_question_id, "still not entirely sure about it",
    )

    # Must NOT be another FOLLOW_UP — either NEXT_QUESTION or COMPLETED,
    # but never chained follow-ups.
    assert second_result.transition_type != TransitionType.FOLLOW_UP

    followup_row = db_session.query(db_models.InterviewQuestion).get(
        followup_result.follow_up_question_id
    )
    # The follow-up row itself has no children.
    children = db_session.query(db_models.InterviewQuestion).filter(
        db_models.InterviewQuestion.parent_question_id == followup_row.id
    ).all()
    assert children == []


# ---------------------------------------------------------------------------
# 4. Invalid/gibberish answer -> retry
# ---------------------------------------------------------------------------
def test_gibberish_answer_transitions_to_retry(db_session):
    user = _make_user(db_session)
    seed_questions(db_session)
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    result = engine.process_answer(user, start_result.next_question_id, "xkjqzwplm")

    assert result.transition_type == TransitionType.RETRY
    assert result.score == 0

    session = db_session.query(db_models.InterviewSession).get(result.session_id)
    assert session.failure_count == 1

    events = db_session.query(db_models.InterviewTransitionEvent).filter_by(
        session_id=session.id
    ).all()
    assert any(e.transition_type == TransitionType.RETRY.value for e in events)


# ---------------------------------------------------------------------------
# 5. Short but valid answer -> evaluation (not rejected as meaningless)
# ---------------------------------------------------------------------------
def test_short_but_valid_answer_is_evaluated(db_session):
    user = _make_user(db_session)
    seed_questions(db_session, questions=[("What is an API endpoint?", "api,endpoint,request,response")])
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    result = engine.process_answer(user, start_result.next_question_id, "An api endpoint responds")

    assert result.transition_type in (TransitionType.NEXT_QUESTION, TransitionType.FOLLOW_UP, TransitionType.COMPLETED)
    assert result.score is not None  # went through real evaluation, not a reject path


# ---------------------------------------------------------------------------
# 6. Final question -> completion
# ---------------------------------------------------------------------------
def test_final_question_transitions_to_completed(db_session):
    user = _make_user(db_session)
    seed_questions(db_session, questions=[("Only question.", "topic")])
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    result = engine.process_answer(
        user, start_result.next_question_id,
        "topic function api endpoint request response query table words here",
    )

    assert result.transition_type == TransitionType.COMPLETED
    assert result.completed is True

    session = db_session.query(db_models.InterviewSession).get(result.session_id)
    assert session.status == "completed"

    events = db_session.query(db_models.InterviewTransitionEvent).filter_by(
        session_id=session.id
    ).all()
    completed_events = [e for e in events if e.transition_type == TransitionType.COMPLETED.value]
    assert len(completed_events) == 1
    assert completed_events[0].new_stage == "completed"


# ---------------------------------------------------------------------------
# 7. Repeated submission -> no duplicate transition
# ---------------------------------------------------------------------------
def test_repeated_submission_raises_and_does_not_duplicate(db_session):
    user = _make_user(db_session)
    seed_questions(db_session)
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    first = engine.process_answer(user, start_result.next_question_id, "not sure maybe something")

    events_before = db_session.query(db_models.InterviewTransitionEvent).count()

    with pytest.raises(EngineError) as exc_info:
        engine.process_answer(user, start_result.next_question_id, "a totally different answer")

    assert exc_info.value.code == EngineErrorCode.ALREADY_ANSWERED

    events_after = db_session.query(db_models.InterviewTransitionEvent).count()
    assert events_after == events_before  # rejected duplicate logs no new transition


# ---------------------------------------------------------------------------
# 8. Concurrent submission -> only one transition
# ---------------------------------------------------------------------------
def test_concurrent_submission_only_one_transition_succeeds(db_session):
    user = _make_user(db_session)
    seed_questions(db_session)

    # Start the interview using its own dedicated session, then close it
    # — the two "concurrent request" threads below each get a session
    # created fresh inside their own thread, so no Session object is
    # ever touched from more than one thread (SQLAlchemy Sessions are
    # not designed for cross-thread reuse, even with
    # check_same_thread=False, which only relaxes the raw DBAPI
    # connection's constraint, not the ORM Session's).
    setup_db = SessionLocal()
    start_result = InterviewEngine(setup_db).start(user, "backend", "google", "easy")
    question_id = start_result.next_question_id
    session_id = start_result.session_id
    setup_db.close()

    results = {}
    errors = {}
    barrier = threading.Barrier(2)

    def run(name, answer_text):
        barrier.wait()
        db = SessionLocal()
        try:
            results[name] = InterviewEngine(db).process_answer(user, question_id, answer_text)
        except EngineError as e:
            errors[name] = e
        finally:
            db.close()

    t1 = threading.Thread(target=run, args=("a", "first concurrent answer text"))
    t2 = threading.Thread(target=run, args=("b", "second concurrent answer text"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    successes = list(results.values())
    failures = list(errors.values())

    # (A) API-equivalent response: exactly one success, exactly one
    # deterministic rejection
    assert len(successes) == 1
    assert len(failures) == 1
    assert failures[0].code == EngineErrorCode.ALREADY_ANSWERED

    # (B) DB state: exactly one answer persisted, no double-processing
    fresh_db = SessionLocal()
    try:
        q = fresh_db.query(db_models.InterviewQuestion).get(question_id)
        assert q.answer_text in ("first concurrent answer text", "second concurrent answer text")

        session = fresh_db.query(db_models.InterviewSession).get(session_id)
        weak_rows = fresh_db.query(db_models.UserWeakArea).filter_by(user_id=session.user_id).all()
        assert len(weak_rows) <= 1

        # Only one real transition (FOLLOW_UP/NEXT_QUESTION/COMPLETED/
        # RETRY) was recorded for the answer processing — no
        # double-processing — on top of the "started" event.
        events = fresh_db.query(db_models.InterviewTransitionEvent).filter_by(
            session_id=session_id
        ).all()
        non_start_events = [e for e in events if "started" not in e.reason.lower()]
        assert len(non_start_events) == 1
    finally:
        fresh_db.close()


# ---------------------------------------------------------------------------
# 9. Follow-up -> next primary question
# ---------------------------------------------------------------------------
def test_followup_answer_leads_to_next_primary_question(db_session):
    user = _make_user(db_session)
    seed_questions(
        db_session,
        questions=[
            ("Tell me about python.", "python,decorators"),
            ("Tell me about sql.", "sql,joins"),
        ],
    )
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    followup_result = engine.process_answer(
        user, start_result.next_question_id, "I am not fully sure about this",
    )
    assert followup_result.transition_type == TransitionType.FOLLOW_UP

    next_result = engine.process_answer(
        user, followup_result.follow_up_question_id,
        "sql joins combine rows from multiple tables using a related column",
    )

    assert next_result.transition_type in (TransitionType.NEXT_QUESTION, TransitionType.COMPLETED)
    if next_result.transition_type == TransitionType.NEXT_QUESTION:
        assert next_result.next_question_id != followup_result.follow_up_question_id


# ---------------------------------------------------------------------------
# 10. Question exhaustion -> deterministic completion
# ---------------------------------------------------------------------------
def test_question_exhaustion_is_deterministic_completion(db_session):
    user = _make_user(db_session)
    seed_questions(db_session, questions=[("Only question.", "topic")])
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    result = engine.process_answer(
        user, start_result.next_question_id,
        "not enough to be strong but still a real answer about the topic",
    )

    # Whatever path is taken (fallback-exhausted or next-question-exhausted),
    # it must land on a deterministic COMPLETED — never raise, never hang.
    assert result.transition_type == TransitionType.COMPLETED
    session = db_session.query(db_models.InterviewSession).get(result.session_id)
    assert session.status == "completed"


# ---------------------------------------------------------------------------
# 11. Cross-user access -> denied
# ---------------------------------------------------------------------------
def test_cross_user_access_denied(db_session):
    victim = _make_user(db_session, "victim-engine@example.com")
    attacker = _make_user(db_session, "attacker-engine@example.com")
    seed_questions(db_session)
    engine = InterviewEngine(db_session)

    start_result = engine.start(victim, "backend", "google", "easy")

    with pytest.raises(EngineError) as exc_info:
        engine.process_answer(attacker, start_result.next_question_id, "trying to answer someone else's question")

    assert exc_info.value.code == EngineErrorCode.NOT_FOUND

    # DB: victim's question untouched
    q = db_session.query(db_models.InterviewQuestion).get(start_result.next_question_id)
    assert q.answer_text is None


# ---------------------------------------------------------------------------
# 12. State already completed -> safe response
# ---------------------------------------------------------------------------
def test_answering_after_completion_is_a_safe_noop(db_session):
    user = _make_user(db_session)
    seed_questions(db_session, questions=[("Only question.", "topic")])
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    first = engine.process_answer(
        user, start_result.next_question_id,
        "topic function api endpoint request response query table words here",
    )
    assert first.transition_type == TransitionType.COMPLETED

    # Start a second question against the same (now-completed) session
    # is not something the API allows directly, so we simulate the edge
    # case at the model level: an unanswered question attached to an
    # already-completed session (e.g. a stale client retry).
    stray_question = db_models.InterviewQuestion(
        session_id=start_result.session_id,
        question_text="Stray question on a completed session.",
        expected_keywords="topic",
        difficulty="easy",
        order_number=99,
    )
    db_session.add(stray_question)
    db_session.commit()
    db_session.refresh(stray_question)

    events_before = db_session.query(db_models.InterviewTransitionEvent).count()

    result = engine.process_answer(user, stray_question.id, "an answer submitted too late")

    assert result.transition_type == TransitionType.COMPLETED
    assert result.completed is True
    assert "already completed" in result.message.lower()

    # DB: the stray question was NOT claimed/mutated, and no new
    # transition event was recorded for this no-op.
    db_session.refresh(stray_question)
    assert stray_question.answer_text is None

    events_after = db_session.query(db_models.InterviewTransitionEvent).count()
    assert events_after == events_before


# ---------------------------------------------------------------------------
# 13. Evaluation attached to correct question/session
# ---------------------------------------------------------------------------
def test_evaluation_and_evidence_are_persisted_against_correct_question(db_session):
    user = _make_user(db_session)
    seed_questions(
        db_session,
        questions=[("Explain how Python functions work.", "python,function,def,return")],
    )
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    result = engine.process_answer(
        user, start_result.next_question_id,
        "A python function is defined using def and can return a value",
    )
    assert result.evaluation is not None

    eval_rows = db_session.query(db_models.AnswerEvaluation).filter_by(
        question_id=start_result.next_question_id
    ).all()
    assert len(eval_rows) == 1
    eval_row = eval_rows[0]
    assert eval_row.user_id == user.id
    assert eval_row.session_id == start_result.session_id
    assert eval_row.strategy_name == "LegacyEvaluationStrategy"
    assert eval_row.overall_score == result.score

    evidence_rows = db_session.query(db_models.EvaluationEvidenceItem).filter_by(
        evaluation_id=eval_row.id
    ).all()
    assert len(evidence_rows) >= 3  # keyword_match, semantic_similarity, answer_length at minimum
    assert all(e.question_id == start_result.next_question_id for e in evidence_rows)
    assert all(e.session_id == start_result.session_id for e in evidence_rows)
    assert all(e.user_id == user.id for e in evidence_rows)

    # RETRY paths (gibberish/meaningless) must NOT persist an evaluation
    # — there's nothing real to persist since the evaluator was never called.
    second_question_id = result.next_question_id or result.follow_up_question_id
    if second_question_id:
        gibberish_result = engine.process_answer(user, second_question_id, "zzqxwplk")
        assert gibberish_result.transition_type == TransitionType.RETRY
        gibberish_eval_rows = db_session.query(db_models.AnswerEvaluation).filter_by(
            question_id=second_question_id
        ).all()
        assert gibberish_eval_rows == []


# ---------------------------------------------------------------------------
# 14. Cross-user isolation of persisted evidence
# ---------------------------------------------------------------------------
def test_evaluation_evidence_cross_user_isolation(db_session):
    user_a = _make_user(db_session, "eval-a@example.com")
    user_b = _make_user(db_session, "eval-b@example.com")
    seed_questions(db_session)
    engine = InterviewEngine(db_session)

    start_a = engine.start(user_a, "backend", "google", "easy")
    engine.process_answer(user_a, start_a.next_question_id, "some real answer text here")

    start_b = engine.start(user_b, "backend", "google", "easy")
    engine.process_answer(user_b, start_b.next_question_id, "a different real answer text")

    evals_a = db_session.query(db_models.AnswerEvaluation).filter_by(user_id=user_a.id).all()
    evals_b = db_session.query(db_models.AnswerEvaluation).filter_by(user_id=user_b.id).all()

    assert len(evals_a) == 1
    assert len(evals_b) == 1
    assert evals_a[0].session_id == start_a.session_id
    assert evals_b[0].session_id == start_b.session_id
    assert evals_a[0].session_id != evals_b[0].session_id

    evidence_a = db_session.query(db_models.EvaluationEvidenceItem).filter_by(user_id=user_a.id).all()
    evidence_b = db_session.query(db_models.EvaluationEvidenceItem).filter_by(user_id=user_b.id).all()
    assert len(evidence_a) > 0
    assert len(evidence_b) > 0
    assert {e.id for e in evidence_a}.isdisjoint({e.id for e in evidence_b})

    # And the ownership check on process_answer itself still denies
    # cross-user access to the underlying question, exactly as before —
    # this milestone doesn't weaken that.
    with pytest.raises(EngineError) as exc_info:
        engine.process_answer(user_b, start_a.next_question_id, "trying to answer A's question as B")
    assert exc_info.value.code == EngineErrorCode.NOT_FOUND


# ---------------------------------------------------------------------------
# Evidence-Backed Weakness Tracking milestone — DB-backed integration
# tests. Pure classifier logic is covered in test_weakness_classifier.py;
# these confirm InterviewEngine's persistence/isolation/no-mutation
# behavior specifically.
# ---------------------------------------------------------------------------

def test_weakness_signals_are_persisted_against_correct_question(db_session):
    user = _make_user(db_session)
    seed_questions(
        db_session,
        questions=[("Explain how Python functions work.", "python,function,def,return")],
    )
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    engine.process_answer(
        user, start_result.next_question_id,
        "A python function is defined using def and can return a value",
    )

    signals = db_session.query(db_models.WeaknessSignal).filter_by(
        question_id=start_result.next_question_id
    ).all()
    assert len(signals) >= 1
    for s in signals:
        assert s.user_id == user.id
        assert s.session_id == start_result.session_id
        assert s.evaluation_id is not None
        assert s.confidence_basis == "heuristic"
        # This question's text says "python", so the conservative topic
        # resolver should attribute it (unlike the "General" fallback
        # the legacy extract_topic() would use for an unmatched question).
        assert s.topic == "Python"
        assert s.persistence_scope == "persistent"


def test_weakness_signals_use_unknown_topic_when_unattributable(db_session):
    user = _make_user(db_session)
    seed_questions(
        db_session,
        questions=[("Describe your approach to solving ambiguous problems.", "approach,strategy")],
    )
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    engine.process_answer(
        user, start_result.next_question_id,
        "I would break the problem down into smaller pieces and iterate",
    )

    signals = db_session.query(db_models.WeaknessSignal).filter_by(
        question_id=start_result.next_question_id
    ).all()
    assert len(signals) >= 1
    for s in signals:
        assert s.topic is None
        assert s.persistence_scope == "session"


def test_no_weakness_signals_for_deferred_dimensions(db_session):
    """Every persisted WeaknessSignal's `source` must be one this
    milestone actually classifies (concept_coverage/relevance/structure)
    — a DEFERRED dimension like technical_correctness must never appear."""
    user = _make_user(db_session)
    seed_questions(db_session)
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    engine.process_answer(user, start_result.next_question_id, "some real answer text here")

    signals = db_session.query(db_models.WeaknessSignal).all()
    assert len(signals) >= 1
    allowed_sources = {"concept_coverage", "relevance", "structure"}
    for s in signals:
        assert s.source in allowed_sources


def test_weakness_signal_persistence_does_not_mutate_session_state(db_session):
    """The weakness layer must never touch session.status,
    current_question, asked_questions, or failure_count — InterviewEngine
    alone owns those, decided entirely before _record_weakness_signals
    is ever called."""
    user = _make_user(db_session)
    seed_questions(db_session)
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    session_before = db_session.query(db_models.InterviewSession).get(start_result.session_id)
    status_before = session_before.status
    current_question_before = session_before.current_question

    engine.process_answer(user, start_result.next_question_id, "a strong real answer with detail")

    db_session.refresh(session_before)
    # current_question and status are allowed to change as a RESULT of
    # the transition itself (that's InterviewEngine's job) — what must
    # NOT happen is the weakness layer changing them independently. We
    # verify this indirectly: calling the classifier and persistence
    # helper directly, in isolation, must not touch the session row at all.
    from services.weakness_classifier import WeaknessClassifier
    from services.evaluation_service import evaluate

    question = db_session.query(db_models.InterviewQuestion).get(start_result.next_question_id)
    evaluation = evaluate(question.answer_text, question.expected_keywords, question.difficulty)
    eval_row = engine._persist_evaluation(session_before, question, evaluation)

    status_snapshot = session_before.status
    current_question_snapshot = session_before.current_question
    asked_questions_snapshot = session_before.asked_questions
    failure_count_snapshot = session_before.failure_count

    engine._record_weakness_signals(session_before, question, evaluation, eval_row)

    assert session_before.status == status_snapshot
    assert session_before.current_question == current_question_snapshot
    assert session_before.asked_questions == asked_questions_snapshot
    assert session_before.failure_count == failure_count_snapshot


def test_weakness_signals_cross_user_isolation(db_session):
    user_a = _make_user(db_session, "weakness-a@example.com")
    user_b = _make_user(db_session, "weakness-b@example.com")
    seed_questions(db_session)
    engine = InterviewEngine(db_session)

    start_a = engine.start(user_a, "backend", "google", "easy")
    engine.process_answer(user_a, start_a.next_question_id, "some real answer text here")

    start_b = engine.start(user_b, "backend", "google", "easy")
    engine.process_answer(user_b, start_b.next_question_id, "a different real answer text")

    signals_a = db_session.query(db_models.WeaknessSignal).filter_by(user_id=user_a.id).all()
    signals_b = db_session.query(db_models.WeaknessSignal).filter_by(user_id=user_b.id).all()

    assert len(signals_a) > 0
    assert len(signals_b) > 0
    assert {s.id for s in signals_a}.isdisjoint({s.id for s in signals_b})
    assert all(s.session_id == start_a.session_id for s in signals_a)
    assert all(s.session_id == start_b.session_id for s in signals_b)


def test_legacy_user_weak_area_still_written_alongside_new_signals(db_session):
    """UserWeakArea (legacy) and WeaknessSignal (new) must both be
    written for a weak answer — this milestone is additive, not a
    replacement. /roadmap's data source is untouched."""
    user = _make_user(db_session)
    seed_questions(db_session, questions=[("Tell me about python.", "python,decorators,generators")])
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    engine.process_answer(user, start_result.next_question_id, "not sure maybe something")

    legacy_rows = db_session.query(db_models.UserWeakArea).filter_by(user_id=user.id).all()
    new_rows = db_session.query(db_models.WeaknessSignal).filter_by(user_id=user.id).all()

    assert len(legacy_rows) == 1  # unchanged legacy behavior: exactly one weak-area log on score < 5
    assert legacy_rows[0].topic == "Python"  # extract_topic()'s classification, unchanged
    assert len(new_rows) >= 1  # the new, additive evidence-backed layer also recorded something

    # get_user_weak_areas / get_weak_topics_list (powering /roadmap) must
    # still work exactly as before, untouched by this milestone.
    from services.weakness_service import get_user_weak_areas, get_weak_topics_list
    weak_areas = get_user_weak_areas(db_session, user.id)
    assert len(weak_areas) == 1
    assert get_weak_topics_list(weak_areas) == ["Python"]


# ---------------------------------------------------------------------------
# Question Engine Phase 1 — integration tests (deterministic selection).
# Pure policy-logic tests (no DB) live in test_question_selection_policy.py;
# these exercise the same policy wired through InterviewEngine + a real DB.
# ---------------------------------------------------------------------------

def test_eligible_candidates_reflect_actual_question_bank_rows(db_session):
    """_eligible_question_candidates must return exactly the QuestionBank
    rows matching role/difficulty — same eligibility rule question_service
    has always used — converted into QuestionCandidate views, no more and
    no fewer."""
    user = _make_user(db_session)
    seed_questions(
        db_session, role="backend", difficulty="easy",
        questions=[
            ("Explain how Python functions work.", "python,function"),
            ("What is a SQL JOIN?", "sql,join"),
        ],
    )
    # A different role and a different difficulty must NOT show up.
    seed_questions(db_session, role="frontend", difficulty="easy",
                    questions=[("Explain CSS flexbox.", "css,flexbox")])
    seed_questions(db_session, role="backend", difficulty="hard",
                    questions=[("Explain database indexing.", "index")])

    engine = InterviewEngine(db_session)
    candidates = engine._eligible_question_candidates("backend", "easy")

    assert len(candidates) == 2
    texts = {c.question_text for c in candidates}
    assert texts == {"Explain how Python functions work.", "What is a SQL JOIN?"}
    assert all(c.difficulty == "easy" for c in candidates)
    # Real QuestionBank ids, not synthesized ones.
    real_ids = {
        row.id for row in db_session.query(db_models.QuestionBank)
        .filter_by(role="backend", difficulty="easy").all()
    }
    assert {c.id for c in candidates} == real_ids


def test_start_uses_deterministic_selection_not_random(db_session):
    """Starting the same interview repeatedly (fresh sessions, identical
    QuestionBank state) must always pick the same first question — the
    old random.choice() based generate_question() is no longer on this
    call path."""
    user_a = _make_user(db_session, "det-a@example.com")
    user_b = _make_user(db_session, "det-b@example.com")
    seed_questions(
        db_session, role="backend", difficulty="easy",
        questions=[
            ("Explain how Python functions work.", "python,function"),
            ("What is a SQL JOIN?", "sql,join"),
            ("What is an API endpoint?", "api,endpoint"),
        ],
    )
    engine = InterviewEngine(db_session)

    result_a = engine.start(user_a, "backend", "google", "easy")
    result_b = engine.start(user_b, "backend", "google", "easy")

    assert result_a.next_question_text == result_b.next_question_text
    # Must be the lowest-id candidate, not an arbitrary one.
    lowest = min(
        db_session.query(db_models.QuestionBank)
        .filter_by(role="backend", difficulty="easy").all(),
        key=lambda q: q.id,
    )
    assert result_a.next_question_text == lowest.question_text


def test_sufficiently_weak_topics_requires_multiple_signals(db_session):
    """A topic must not be treated as 'sufficiently weak' off a single
    answer, even though one weak answer can produce more than one
    WeaknessSignal row (one per weak dimension) — see the
    COUNT(DISTINCT question_id) fix in _sufficiently_weak_topics."""
    user = _make_user(db_session)
    seed_questions(db_session, questions=[("Tell me about python.", "python,decorators,generators")])
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    engine.process_answer(user, start_result.next_question_id, "not sure maybe something vague")

    # One weak answer may have produced multiple WeaknessSignal rows
    # (multiple weak dimensions) but only ONE independent answer.
    signal_rows = db_session.query(db_models.WeaknessSignal).filter_by(user_id=user.id).all()
    assert len(signal_rows) >= 1

    weak_topics_default = engine._sufficiently_weak_topics(user.id)  # default minimum_signals=2
    assert "Python" not in weak_topics_default

    weak_topics_relaxed = engine._sufficiently_weak_topics(user.id, minimum_signals=1)
    assert "Python" in weak_topics_relaxed


def test_sufficiently_weak_topics_cross_user_isolation(db_session):
    """One user's accumulated weak-topic evidence must never leak into
    another user's _sufficiently_weak_topics() result."""
    user_a = _make_user(db_session, "weak-iso-a@example.com")
    user_b = _make_user(db_session, "weak-iso-b@example.com")
    seed_questions(db_session, questions=[("Tell me about python.", "python,decorators,generators")])
    engine = InterviewEngine(db_session)

    # user_a answers weakly twice (two independent questions/answers) so
    # "Python" clears the default threshold of 2 for user_a only.
    start_a1 = engine.start(user_a, "backend", "google", "easy")
    engine.process_answer(user_a, start_a1.next_question_id, "not sure maybe something vague")
    seed_questions(db_session, questions=[("Tell me more about python.", "python,decorators,generators")])
    start_a2 = engine.start(user_a, "backend", "google", "easy")
    engine.process_answer(user_a, start_a2.next_question_id, "still not sure honestly")

    start_b = engine.start(user_b, "backend", "google", "easy")
    engine.process_answer(user_b, start_b.next_question_id, "not sure maybe something vague")

    weak_topics_a = engine._sufficiently_weak_topics(user_a.id)
    weak_topics_b = engine._sufficiently_weak_topics(user_b.id)

    assert "Python" in weak_topics_a
    assert "Python" not in weak_topics_b  # only one weak answer for user_b


def test_question_selection_does_not_mutate_session_before_engine_commits(db_session):
    """QuestionSelectionPolicy.select() itself must not touch the DB or
    the session row — only InterviewEngine, after receiving the
    decision, performs the actual mutation/commit."""
    user = _make_user(db_session)
    seed_questions(
        db_session, role="backend", difficulty="easy",
        questions=[
            ("Explain how Python functions work.", "python,function"),
            ("What is a SQL JOIN?", "sql,join"),
        ],
    )
    engine = InterviewEngine(db_session)
    start_result = engine.start(user, "backend", "google", "easy")

    session = db_session.query(db_models.InterviewSession).get(start_result.session_id)
    current_question_before = session.current_question
    asked_questions_before = session.asked_questions

    candidates = engine._eligible_question_candidates("backend", "easy")
    context = QuestionSelectionContext(
        session_id=session.id, role="backend", stage=session.current_stage,
        current_difficulty="easy", asked_question_texts=engine._asked_questions(session),
    )
    # Calling the pure policy directly must not change anything, even
    # though it returns a real, usable decision.
    decision = engine._question_selection_policy.select(context, candidates)

    db_session.refresh(session)
    assert decision.selected_question_id is not None
    assert session.current_question == current_question_before
    assert session.asked_questions == asked_questions_before


def test_followups_are_never_selected_as_primary_candidates(db_session):
    """A follow-up InterviewQuestion row (is_followup=True) must never be
    eligible for selection as a primary next question — candidates are
    built from QuestionBank rows only, which have no concept of
    follow-ups at all."""
    user = _make_user(db_session)
    seed_questions(db_session, questions=[("Tell me about python.", "python,decorators")])
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    # Weak answer -> creates a follow-up InterviewQuestion row.
    result = engine.process_answer(user, start_result.next_question_id, "I am not fully sure about this")
    assert result.transition_type == TransitionType.FOLLOW_UP
    followup_row = db_session.query(db_models.InterviewQuestion).get(result.follow_up_question_id)
    assert followup_row.is_followup is True

    # The candidate-gathering helper only ever queries QuestionBank, so
    # the follow-up's text (synthesized, not a QuestionBank row) cannot
    # appear as a candidate id or text.
    candidates = engine._eligible_question_candidates("backend", "easy")
    assert followup_row.question_text not in [c.question_text for c in candidates]
    assert followup_row.id not in [c.id for c in candidates]  # different id space entirely (InterviewQuestion vs QuestionBank)
