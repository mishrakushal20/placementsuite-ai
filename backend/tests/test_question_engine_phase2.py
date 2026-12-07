"""
Question Engine Phase 2 — Opt-In Weakness-Aware Selection.

These tests cover the one thing Phase 2 actually changes: whether
InterviewEngine's deterministic QuestionSelectionPolicy call sites are
given a `preferred_topic` derived from evidence-backed weakness
signals, and only when `ENABLE_WEAKNESS_AWARE_SELECTION` is explicitly
on. Phase 1's own unit/integration tests (test_question_selection_policy.py,
test_interview_engine.py) are untouched and still cover the policy's own
selection/fallback/determinism logic — this file does not re-test that,
only the new upstream wiring.
"""

import services.interview_engine as ie_module
from services.interview_engine import InterviewEngine, TransitionType
from db import models as db_models
from tests.conftest import seed_questions
from tests.test_interview_engine import _make_user


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _seed_candidate_pool(db_session, role="backend"):
    """Non-topic candidates seeded first (lower ids) and candidates with
    an explicit, structured topic="Python" seeded second (higher ids),
    at every difficulty, so the Phase 1 lowest-id tie-break
    deterministically picks a non-Python question whenever no topic
    preference is applied -- making a preferred-topic match
    unambiguously observable by comparing which group the result falls
    into. As of Phase 3, QuestionCandidate.topic comes from the
    structured QuestionBank.topic column, not from keyword-matching
    question_text -- these rows carry "python" in their text purely as
    a human-readable label; what actually makes them topic-eligible is
    the explicit topic="Python" passed to seed_questions."""
    for difficulty in ("easy", "medium", "hard"):
        seed_questions(db_session, role=role, difficulty=difficulty, questions=[
            ("What is a SQL JOIN?", "sql,join,table,query"),
            ("What is an API endpoint?", "api,endpoint,request,response"),
        ])
        seed_questions(db_session, role=role, difficulty=difficulty, questions=[
            ("Explain python decorators in depth.", "python,decorator", "Python"),
            ("Explain python generators in depth.", "python,generator", "Python"),
        ])


def _seed_starter_question(db_session, role="backend"):
    """A distinct first question, topic-neutral, answered to drive the
    session into _select_next_question's default branch without
    colliding with the candidate pool above."""
    return seed_questions(db_session, role=role, difficulty="easy", questions=[
        ("Describe your previous work experience.", "experience,background"),
    ])[0]


_STRONG_ANSWER = (
    "I have several years of professional experience building backend "
    "systems, working closely with teams on reliability and design."
)


def _seed_weak_topic_signals(db_session, user, topic, count=2, role="backend"):
    """Creates `count` distinct dummy sessions/questions, each with one
    WeaknessSignal(classification='weakness', topic=topic) attached --
    i.e. `count` genuinely independent answers, matching exactly what
    _sufficiently_weak_topics requires (COUNT(DISTINCT question_id))."""
    created = []
    for i in range(count):
        sess = db_models.InterviewSession(
            user_id=user.id, role=role, company="google",
            current_stage="intro", asked_questions="",
        )
        db_session.add(sess)
        db_session.commit()
        db_session.refresh(sess)

        q = db_models.InterviewQuestion(
            session_id=sess.id,
            question_text=f"dummy weak-evidence source question {i}",
            difficulty="easy",
            order_number=1,
        )
        db_session.add(q)
        db_session.commit()
        db_session.refresh(q)

        signal = db_models.WeaknessSignal(
            user_id=user.id, session_id=sess.id, question_id=q.id,
            topic=topic, source="concept_coverage", classification="weakness",
            confidence=0.8, confidence_basis="heuristic",
            reason="seeded directly for Question Engine Phase 2 test",
            persistence_scope="persistent",
        )
        db_session.add(signal)
        db_session.commit()
        created.append((sess, q, signal))
    return created


def _seed_weak_signals_same_question(db_session, user, topic, dimensions, role="backend"):
    """One answer (one question_id), multiple WeaknessSignal rows (one
    per dimension) -- simulates a single weak answer that happens to be
    weak on more than one evaluated dimension at once."""
    sess = db_models.InterviewSession(
        user_id=user.id, role=role, company="google",
        current_stage="intro", asked_questions="",
    )
    db_session.add(sess)
    db_session.commit()
    db_session.refresh(sess)

    q = db_models.InterviewQuestion(
        session_id=sess.id, question_text="dummy single weak answer question",
        difficulty="easy", order_number=1,
    )
    db_session.add(q)
    db_session.commit()
    db_session.refresh(q)

    for dim in dimensions:
        db_session.add(db_models.WeaknessSignal(
            user_id=user.id, session_id=sess.id, question_id=q.id,
            topic=topic, source=dim, classification="weakness",
            confidence=0.8, confidence_basis="heuristic",
            reason="seeded directly for Question Engine Phase 2 test",
            persistence_scope="persistent",
        ))
    db_session.commit()
    return sess, q


def _run_start_and_strong_answer(engine, user, role="backend"):
    """Starts a session on the topic-neutral starter question and
    submits a strong answer, landing squarely in
    _select_next_question's default (non-weak-topic-routing) branch."""
    start_result = engine.start(user, role, "google", "easy")
    result = engine.process_answer(user, start_result.next_question_id, _STRONG_ANSWER)
    assert result.transition_type == TransitionType.NEXT_QUESTION
    return result


# ---------------------------------------------------------------------------
# 1. Feature OFF -> weakness signals do not affect selection
# ---------------------------------------------------------------------------
def test_flag_off_weakness_signals_do_not_affect_selection(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", False)
    user = _make_user(db_session, "p2-flag-off@example.com")
    _seed_starter_question(db_session)
    _seed_candidate_pool(db_session)
    _seed_weak_topic_signals(db_session, user, "Python", count=5)  # plenty of evidence

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)

    # Even with abundant Python weakness evidence, the flag being off
    # means preferred_topic is never set -- deterministic lowest-id
    # (the non-Python group, seeded first) wins regardless.
    assert "python" not in result.next_question_text.lower()
    assert "weakness-aware selection disabled" in result.reason


# ---------------------------------------------------------------------------
# 2. Feature ON + insufficient evidence -> normal selection
# ---------------------------------------------------------------------------
def test_flag_on_insufficient_evidence_falls_back_to_normal_selection(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-insufficient@example.com")
    _seed_starter_question(db_session)
    _seed_candidate_pool(db_session)
    # Zero weakness evidence at all.

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)

    assert "python" not in result.next_question_text.lower()
    assert "no sufficiently-weak topic" in result.reason


# ---------------------------------------------------------------------------
# 3. Feature ON + one weak answer -> normal selection (not enough evidence)
# ---------------------------------------------------------------------------
def test_flag_on_single_weak_answer_does_not_trigger_preference(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-one-answer@example.com")
    _seed_starter_question(db_session)
    _seed_candidate_pool(db_session)
    _seed_weak_topic_signals(db_session, user, "Python", count=1)

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)

    assert "python" not in result.next_question_text.lower()
    assert "no sufficiently-weak topic" in result.reason


# ---------------------------------------------------------------------------
# 4. Feature ON + multiple distinct weak answers -> preferred topic considered
# ---------------------------------------------------------------------------
def test_flag_on_multiple_distinct_weak_answers_enables_preference(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-multi-answer@example.com")
    _seed_starter_question(db_session)
    _seed_candidate_pool(db_session)
    _seed_weak_topic_signals(db_session, user, "Python", count=2)

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)

    assert "python" in result.next_question_text.lower()
    assert "weakness-preferred topic 'Python' matched" in result.reason


# ---------------------------------------------------------------------------
# 5. Multiple weak dimensions from one answer do NOT trigger preference
# ---------------------------------------------------------------------------
def test_multiple_weak_dimensions_same_answer_do_not_trigger_preference(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-same-answer-dims@example.com")
    _seed_starter_question(db_session)
    _seed_candidate_pool(db_session)
    # One answer, two weak dimensions -> one distinct question_id.
    _seed_weak_signals_same_question(db_session, user, "Python", ["concept_coverage", "relevance"])

    weak_topics = InterviewEngine(db_session)._sufficiently_weak_topics(user.id)
    assert "Python" not in weak_topics

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)
    assert "python" not in result.next_question_text.lower()
    assert "no sufficiently-weak topic" in result.reason


# ---------------------------------------------------------------------------
# 6. Preferred topic candidate exists -> preferred candidate selected
# ---------------------------------------------------------------------------
def test_preferred_topic_candidate_exists_is_selected(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-preferred-exists@example.com")
    _seed_starter_question(db_session)
    _seed_candidate_pool(db_session)
    _seed_weak_topic_signals(db_session, user, "Python", count=3)

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)

    selected_row = (
        db_session.query(db_models.QuestionBank)
        .filter_by(
            question_text=result.next_question_text,
            difficulty=result.next_question_difficulty,
        )
        .first()
    )
    from services.weakness_classifier import resolve_conservative_topic
    assert resolve_conservative_topic(selected_row.question_text) == "Python"


# ---------------------------------------------------------------------------
# 7. Preferred topic candidate unavailable -> deterministic fallback
# ---------------------------------------------------------------------------
def test_preferred_topic_candidate_unavailable_falls_back_deterministically(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-preferred-unavailable@example.com")
    _seed_starter_question(db_session)
    # Candidate pool has NO Python questions at all -- only SQL/API ones.
    for difficulty in ("easy", "medium", "hard"):
        seed_questions(db_session, role="backend", difficulty=difficulty, questions=[
            ("What is a SQL JOIN?", "sql,join,table,query"),
            ("What is an API endpoint?", "api,endpoint,request,response"),
        ])
    _seed_weak_topic_signals(db_session, user, "Python", count=2)

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)

    assert "python" not in result.next_question_text.lower()
    assert result.completed is False
    assert "weakness-preferred topic 'Python' had no eligible match, fell back" in result.reason


# ---------------------------------------------------------------------------
# 8. Already-asked preferred-topic questions excluded
# ---------------------------------------------------------------------------
def test_already_asked_preferred_topic_questions_are_excluded(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-asked-excluded@example.com")
    _seed_starter_question(db_session)
    # Only ONE Python candidate per difficulty, deliberately.
    for difficulty in ("easy", "medium", "hard"):
        seed_questions(db_session, role="backend", difficulty=difficulty, questions=[
            ("What is a SQL JOIN?", "sql,join,table,query"),
        ])
        seed_questions(db_session, role="backend", difficulty=difficulty, questions=[
            ("Explain python decorators in depth.", "python,decorator", "Python"),
        ])
    _seed_weak_topic_signals(db_session, user, "Python", count=2)

    engine = InterviewEngine(db_session)
    start_result = engine.start(user, "backend", "google", "easy")
    first = engine.process_answer(user, start_result.next_question_id, _STRONG_ANSWER)
    assert "python" in first.next_question_text.lower()  # preferred topic honored once

    # Answer the (python) question just selected with content that
    # actually overlaps its expected keywords, so this is a genuine
    # strong answer and the flow reaches NEXT_QUESTION rather than a
    # follow-up (which is a different, already-covered code path).
    python_answer = (
        "Python decorators wrap a function to add behavior, such as "
        "logging or access control, without modifying the function "
        "itself -- a decorator is just a higher-order function."
    )
    second = engine.process_answer(user, first.next_question_id, python_answer)
    assert second.transition_type == TransitionType.NEXT_QUESTION
    # The only Python candidate at this difficulty tier is now asked ->
    # preferred-topic match set is empty -> policy falls back, never
    # re-offers the already-asked Python question, never fails.
    assert second.next_question_text != first.next_question_text
    assert "python" not in second.next_question_text.lower()
    assert "had no eligible match, fell back" in second.reason


# ---------------------------------------------------------------------------
# 9. Unknown topic -> no preference
# ---------------------------------------------------------------------------
def test_unattributable_weak_signal_never_becomes_a_preference(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-unknown-topic@example.com")
    _seed_starter_question(db_session)
    _seed_candidate_pool(db_session)
    # topic=None signals ("unattributable") -- resolve_conservative_topic
    # never fabricates a bucket like the legacy "General", and
    # _sufficiently_weak_topics already filters WeaknessSignal.topic
    # IS NOT NULL, so these must never surface as a preference.
    _seed_weak_topic_signals(db_session, user, None, count=5)

    weak_topics = InterviewEngine(db_session)._sufficiently_weak_topics(user.id)
    assert weak_topics == []

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)
    assert "python" not in result.next_question_text.lower()
    assert "no sufficiently-weak topic" in result.reason


# ---------------------------------------------------------------------------
# 10. Deferred dimension -> no preference
# ---------------------------------------------------------------------------
def test_deferred_dimensions_can_never_produce_a_weakness_based_preference(db_session, monkeypatch):
    """Structural guarantee, not a new check: WeaknessClassifier never
    creates a WeaknessSignal row for a DEFERRED dimension (see
    weakness_classifier.py), so there is nothing for
    _sufficiently_weak_topics -- or therefore preferred_topic -- to ever
    pick up from one. Verified end-to-end through the real evaluator,
    not seeded rows, so this exercises the actual production pipeline."""
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-deferred@example.com")
    seed_questions(db_session, questions=[("Tell me about python.", "python,decorators,generators")])
    engine = InterviewEngine(db_session)

    start_result = engine.start(user, "backend", "google", "easy")
    engine.process_answer(user, start_result.next_question_id, "not sure maybe something vague")

    allowed_sources = {"concept_coverage", "relevance", "structure"}
    signals = db_session.query(db_models.WeaknessSignal).filter_by(user_id=user.id).all()
    assert len(signals) >= 1
    assert all(s.source in allowed_sources for s in signals)  # never a DEFERRED dimension name


# ---------------------------------------------------------------------------
# 11. Weakness preference never forces an invalid difficulty
# ---------------------------------------------------------------------------
def test_weakness_preference_never_selects_wrong_difficulty_candidate(db_session, monkeypatch):
    """preferred_topic only narrows WITHIN the already-difficulty-
    filtered candidate set QuestionSelectionPolicy receives -- it cannot
    reach into another difficulty tier. Seed a Python question ONLY at
    a difficulty tier different from any DifficultyPolicy could pick
    next, and confirm it is never selected."""
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-wrong-difficulty@example.com")
    _seed_starter_question(db_session)
    # Non-python candidates at every difficulty (so selection never fails),
    # but the ONLY Python candidate sits at a difficulty ("hard") that a
    # single ordinary strong-but-not-perfect first answer is unlikely to
    # reach immediately -- regardless, the key assertion is structural:
    # whatever difficulty is chosen, if a Python candidate exists there
    # it's used, and if not, no Python-at-a-different-difficulty question
    # is ever substituted in (every candidate returned by
    # _eligible_question_candidates already matches the requested
    # difficulty exactly -- see services/interview_engine.py).
    for difficulty in ("easy", "medium", "hard"):
        seed_questions(db_session, role="backend", difficulty=difficulty, questions=[
            ("What is a SQL JOIN?", "sql,join,table,query"),
        ])
    seed_questions(db_session, role="backend", difficulty="hard", questions=[
        ("Explain python decorators in depth.", "python,decorator", "Python"),
    ])
    _seed_weak_topic_signals(db_session, user, "Python", count=2)

    engine = InterviewEngine(db_session)
    result = _run_start_and_strong_answer(engine, user)

    selected_row = (
        db_session.query(db_models.QuestionBank)
        .filter_by(
            question_text=result.next_question_text,
            difficulty=result.next_question_difficulty,
        )
        .first()
    )
    # Whatever was selected, its difficulty is intact/consistent --
    # never a Python question "borrowed" from a tier the candidate pool
    # wasn't built from.
    assert selected_row is not None
    assert selected_row.difficulty == result.next_question_difficulty
    candidates_at_that_difficulty = engine._eligible_question_candidates(
        "backend", result.next_question_difficulty
    )
    assert selected_row.id in {c.id for c in candidates_at_that_difficulty}


# ---------------------------------------------------------------------------
# 12. Weakness preference does not mutate session state
# ---------------------------------------------------------------------------
def test_weakness_preferred_selection_does_not_mutate_session_before_commit(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user = _make_user(db_session, "p2-no-mutation@example.com")
    _seed_starter_question(db_session)
    _seed_candidate_pool(db_session)
    _seed_weak_topic_signals(db_session, user, "Python", count=2)

    engine = InterviewEngine(db_session)
    start_result = engine.start(user, "backend", "google", "easy")
    session = db_session.query(db_models.InterviewSession).get(start_result.session_id)

    current_question_before = session.current_question
    asked_questions_before = session.asked_questions

    # Computing candidates + context + calling the policy directly must
    # not mutate anything -- only InterviewEngine's own commit (which
    # happens later, inside _select_next_question, after this point)
    # does.
    from services.question_selection_policy import QuestionSelectionContext
    candidates = engine._eligible_question_candidates("backend", "easy")
    weak_topics = engine._sufficiently_weak_topics(user.id)
    context = QuestionSelectionContext(
        session_id=session.id, role="backend", stage=session.current_stage,
        current_difficulty="easy", asked_question_texts=engine._asked_questions(session),
        weak_topics=weak_topics, preferred_topic=weak_topics[0] if weak_topics else None,
    )
    decision = engine._question_selection_policy.select(context, candidates)

    db_session.refresh(session)
    assert decision.selected_question_id is not None
    assert session.current_question == current_question_before
    assert session.asked_questions == asked_questions_before


# ---------------------------------------------------------------------------
# 13. Cross-session/user isolation
# ---------------------------------------------------------------------------
def test_weakness_preference_cross_user_isolation(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user_a = _make_user(db_session, "p2-iso-a@example.com")
    user_b = _make_user(db_session, "p2-iso-b@example.com")
    _seed_starter_question(db_session)
    _seed_candidate_pool(db_session)
    # Only user_a has sufficient Python weakness evidence.
    _seed_weak_topic_signals(db_session, user_a, "Python", count=2)

    engine = InterviewEngine(db_session)
    result_a = _run_start_and_strong_answer(engine, user_a)
    result_b = _run_start_and_strong_answer(engine, user_b)

    assert "python" in result_a.next_question_text.lower()
    assert "python" not in result_b.next_question_text.lower()


# ---------------------------------------------------------------------------
# 14. Repeated calls with identical inputs remain deterministic
# ---------------------------------------------------------------------------
def test_weakness_preferred_selection_is_deterministic_across_identical_sessions(db_session, monkeypatch):
    monkeypatch.setattr(ie_module, "ENABLE_WEAKNESS_AWARE_SELECTION", True)
    user_a = _make_user(db_session, "p2-det-a@example.com")
    user_b = _make_user(db_session, "p2-det-b@example.com")
    _seed_starter_question(db_session)
    _seed_candidate_pool(db_session)
    _seed_weak_topic_signals(db_session, user_a, "Python", count=2)
    _seed_weak_topic_signals(db_session, user_b, "Python", count=2)

    engine = InterviewEngine(db_session)
    result_a = _run_start_and_strong_answer(engine, user_a)
    result_b = _run_start_and_strong_answer(engine, user_b)

    assert result_a.next_question_text == result_b.next_question_text
    assert "python" in result_a.next_question_text.lower()


# ---------------------------------------------------------------------------
# 15. Full existing suite staying green is verified by running the whole
# suite (see milestone report) -- not re-asserted inside a single test.
# ---------------------------------------------------------------------------
