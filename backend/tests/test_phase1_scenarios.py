"""
Phase 0 / Phase 1 scenario matrix.

Per the master documentation's Table 8 and the Phase 1 brief, every
scenario here asserts BOTH:
  (A) the HTTP response, and
  (B) the resulting database state —
a passing HTTP response alone is not treated as a passing test.
"""

import threading

from db import models as db_models
from tests.conftest import register_and_login, seed_questions, start_interview


# ---------------------------------------------------------------------------
# Strong answer
# ---------------------------------------------------------------------------
def test_strong_answer_scores_high_and_advances_session(client, db_session):
    auth = register_and_login(client, "strong@example.com")
    # Two easy questions (so the session isn't exhausted after one
    # answer); the answer below deliberately covers both questions'
    # keyword sets so the test doesn't depend on which one the
    # (randomized) question selection happens to pick first. A strong
    # answer escalates difficulty to "hard" for the next question, so a
    # hard-difficulty question must also exist or the pool will look
    # exhausted for the wrong reason.
    seed_questions(
        db_session,
        role="backend",
        difficulty="easy",
        questions=[
            ("Explain how Python functions work.", "python,function,def,return"),
            ("What is a SQL JOIN?", "sql,join,table,query"),
        ],
    )
    seed_questions(
        db_session,
        role="backend",
        difficulty="hard",
        questions=[("Explain database indexing trade-offs.", "index,database,tradeoff")],
    )

    start_res = start_interview(client, auth)
    assert start_res.status_code == 200
    question_id = start_res.json()["question_id"]

    strong_answer = (
        "A python function is defined using def and can return a value; "
        "functions let you organize code into reusable blocks. Separately, "
        "a sql join combines rows from more than one table using a query "
        "based on a related column between them."
    )

    res = client.post(
        "/interview/answer",
        json={"question_id": question_id, "answer": strong_answer},
        headers={"Authorization": auth},
    )

    # (A) API response
    assert res.status_code == 200
    body = res.json()
    assert body["score"] >= 5
    assert body["completed"] is False

    # (B) DB state
    q = db_session.query(db_models.InterviewQuestion).get(question_id)
    db_session.refresh(q)
    assert q.answer_text == strong_answer
    assert q.score == body["score"]

    session = db_session.query(db_models.InterviewSession).first()
    db_session.refresh(session)
    # A strong answer must not create a weak-area record.
    weak_rows = db_session.query(db_models.UserWeakArea).filter_by(
        user_id=session.user_id
    ).all()
    assert weak_rows == []


# ---------------------------------------------------------------------------
# Weak answer
# ---------------------------------------------------------------------------
def test_weak_answer_scores_low_and_logs_weakness(client, db_session):
    auth = register_and_login(client, "weak@example.com")
    seed_questions(db_session)

    question_id = start_interview(client, auth).json()["question_id"]

    weak_answer = "not sure maybe something about it"  # >=3 words, avoids the meaningless-answer gate

    res = client.post(
        "/interview/answer",
        json={"question_id": question_id, "answer": weak_answer},
        headers={"Authorization": auth},
    )

    # (A) API response
    assert res.status_code == 200
    body = res.json()
    assert body["score"] < 5

    # (B) DB state: a weak-area row must exist for this user
    q = db_session.query(db_models.InterviewQuestion).get(question_id)
    session = db_session.query(db_models.InterviewSession).get(q.session_id)
    weak_rows = db_session.query(db_models.UserWeakArea).filter_by(
        user_id=session.user_id
    ).all()
    assert len(weak_rows) == 1
    assert weak_rows[0].score == body["score"]


# ---------------------------------------------------------------------------
# Gibberish
# ---------------------------------------------------------------------------
def test_gibberish_answer_is_rejected_without_scoring(client, db_session):
    auth = register_and_login(client, "gibberish@example.com")
    seed_questions(db_session)

    question_id = start_interview(client, auth).json()["question_id"]

    res = client.post(
        "/interview/answer",
        json={"question_id": question_id, "answer": "xkjqzwplm"},
        headers={"Authorization": auth},
    )

    # (A) API response
    assert res.status_code == 200
    body = res.json()
    assert body["score"] == 0
    assert "meaningless" in body["feedback"].lower() or "random" in body["feedback"].lower()

    # (B) DB state: failure_count incremented, but no real score/weak-area
    # was recorded from this non-answer (the question's `answer_text` is
    # still set, per the "claim the row" design, but `score` stays unset).
    q = db_session.query(db_models.InterviewQuestion).get(question_id)
    session = db_session.query(db_models.InterviewSession).get(q.session_id)
    assert session.failure_count == 1
    assert q.score is None


# ---------------------------------------------------------------------------
# Short but valid answer
# ---------------------------------------------------------------------------
def test_short_but_valid_answer_is_scored_not_rejected(client, db_session):
    auth = register_and_login(client, "short@example.com")
    seed_questions(
        db_session,
        questions=[("What is an API endpoint?", "api,endpoint,request,response")],
    )

    question_id = start_interview(client, auth).json()["question_id"]

    # 4 words: passes the >=3-word gate but is still a real, on-topic answer.
    res = client.post(
        "/interview/answer",
        json={"question_id": question_id, "answer": "An api endpoint responds"},
        headers={"Authorization": auth},
    )

    # (A) API response: goes through real evaluation, not the reject path
    assert res.status_code == 200
    body = res.json()
    assert "score" in body
    assert "meaningless" not in body["feedback"].lower() if isinstance(body.get("feedback"), str) else True

    # (B) DB state: this went through real scoring (score is set), and did
    # NOT increment failure_count via the meaningless-answer gate.
    q = db_session.query(db_models.InterviewQuestion).get(question_id)
    session = db_session.query(db_models.InterviewSession).get(q.session_id)
    assert q.score is not None
    assert session.failure_count == 0


# ---------------------------------------------------------------------------
# Repeated answer (same question_id answered twice)
# ---------------------------------------------------------------------------
def test_repeated_answer_is_rejected_and_does_not_corrupt_state(client, db_session):
    auth = register_and_login(client, "repeat@example.com")
    seed_questions(db_session)

    question_id = start_interview(client, auth).json()["question_id"]

    first = client.post(
        "/interview/answer",
        json={"question_id": question_id, "answer": "not sure maybe something"},
        headers={"Authorization": auth},
    )
    assert first.status_code == 200
    first_score = first.json()["score"]

    session_before = db_session.query(db_models.InterviewSession).first()
    db_session.refresh(session_before)
    weak_count_before = db_session.query(db_models.UserWeakArea).filter_by(
        user_id=session_before.user_id
    ).count()

    second = client.post(
        "/interview/answer",
        json={"question_id": question_id, "answer": "a completely different answer now"},
        headers={"Authorization": auth},
    )

    # (A) API response: rejected, not silently re-scored
    assert second.status_code == 409

    # (B) DB state: original answer/score untouched, no duplicate weak-area row
    q = db_session.query(db_models.InterviewQuestion).get(question_id)
    db_session.refresh(q)
    assert q.answer_text == "not sure maybe something"
    assert q.score == first_score

    weak_count_after = db_session.query(db_models.UserWeakArea).filter_by(
        user_id=session_before.user_id
    ).count()
    assert weak_count_after == weak_count_before


# ---------------------------------------------------------------------------
# Repeated question (no duplicate primary question before exhaustion)
# ---------------------------------------------------------------------------
def test_no_duplicate_primary_question_before_exhaustion(client, db_session):
    auth = register_and_login(client, "noduplicate@example.com")
    seed_questions(
        db_session,
        questions=[
            ("Q1 about python.", "python"),
            ("Q2 about sql.", "sql"),
            ("Q3 about api.", "api"),
        ],
    )

    seen_question_texts = []

    start_res = start_interview(client, auth)
    question_id = start_res.json()["question_id"]
    seen_question_texts.append(start_res.json()["question"])

    # Answer strongly each time (score >= 5) to avoid follow-up branches,
    # so every turn advances to a fresh primary question.
    for _ in range(2):
        res = client.post(
            "/interview/answer",
            json={
                "question_id": question_id,
                "answer": "python sql api function join endpoint request response query table",
            },
            headers={"Authorization": auth},
        )
        body = res.json()
        if body.get("completed"):
            break
        seen_question_texts.append(body["next_question"])
        question_id = body["next_question_id"]

    # (A) + (B): no primary question text repeats within the session
    assert len(seen_question_texts) == len(set(seen_question_texts))

    session = db_session.query(db_models.InterviewSession).first()
    asked = session.asked_questions.split("|||") if session.asked_questions else []
    assert len(asked) == len(set(asked))


# ---------------------------------------------------------------------------
# Question-pool exhaustion
# ---------------------------------------------------------------------------
def test_question_pool_exhaustion_marks_session_completed(client, db_session):
    auth = register_and_login(client, "exhaust@example.com")
    # Only ONE easy question exists for this role -> exhausted immediately
    # after the first answer.
    seed_questions(db_session, questions=[("Only question.", "topic")])

    question_id = start_interview(client, auth).json()["question_id"]

    res = client.post(
        "/interview/answer",
        json={"question_id": question_id, "answer": "topic function api endpoint request response query table many words here"},
        headers={"Authorization": auth},
    )

    # (A) API response
    assert res.status_code == 200
    body = res.json()
    assert body["completed"] is True

    # (B) DB state: session.status must actually be "completed", not just
    # the HTTP response claiming so (this was a real bug — see
    # docs/PHASE0_PHASE1_REPORT.md).
    session = db_session.query(db_models.InterviewSession).first()
    db_session.refresh(session)
    assert session.status == "completed"


# ---------------------------------------------------------------------------
# Cross-user access
# ---------------------------------------------------------------------------
def test_cross_user_cannot_access_or_answer_another_users_question(client, db_session):
    auth_a = register_and_login(client, "victim@example.com")
    auth_b = register_and_login(client, "attacker@example.com")
    seed_questions(db_session)

    victim_question_id = start_interview(client, auth_a).json()["question_id"]
    victim_session_id = (
        db_session.query(db_models.InterviewQuestion)
        .get(victim_question_id)
        .session_id
    )

    # (A) API response: attacker gets 404s, not the victim's data
    answer_res = client.post(
        "/interview/answer",
        json={"question_id": victim_question_id, "answer": "trying to answer someone else's question"},
        headers={"Authorization": auth_b},
    )
    assert answer_res.status_code == 404

    complete_res = client.get(
        f"/interview/complete?session_id={victim_session_id}",
        headers={"Authorization": auth_b},
    )
    assert complete_res.status_code == 404

    next_res = client.post(
        f"/interview/next?session_id={victim_session_id}",
        headers={"Authorization": auth_b},
    )
    assert next_res.status_code == 404

    # (B) DB state: the victim's question is untouched by the attacker's attempt
    q = db_session.query(db_models.InterviewQuestion).get(victim_question_id)
    db_session.refresh(q)
    assert q.answer_text is None


# ---------------------------------------------------------------------------
# Concurrent submissions
# ---------------------------------------------------------------------------
def test_concurrent_duplicate_submissions_only_one_succeeds(client, db_session):
    auth = register_and_login(client, "concurrent@example.com")
    seed_questions(db_session)

    question_id = start_interview(client, auth).json()["question_id"]

    results = []
    barrier = threading.Barrier(2)

    def submit(answer_text):
        barrier.wait()
        r = client.post(
            "/interview/answer",
            json={"question_id": question_id, "answer": answer_text},
            headers={"Authorization": auth},
        )
        results.append(r)

    t1 = threading.Thread(target=submit, args=("first concurrent answer text",))
    t2 = threading.Thread(target=submit, args=("second concurrent answer text",))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    status_codes = sorted(r.status_code for r in results)

    # (A) API response: exactly one 200, exactly one 409
    assert status_codes == [200, 409]

    # (B) DB state: exactly one answer persisted, no double-processing
    q = db_session.query(db_models.InterviewQuestion).get(question_id)
    db_session.refresh(q)
    assert q.answer_text in ("first concurrent answer text", "second concurrent answer text")

    session = db_session.query(db_models.InterviewSession).first()
    db_session.refresh(session)
    # current_question must have advanced by exactly one step's worth of
    # processing, not been double-incremented by a race.
    assert session.current_question in (1, 2)  # 1 if follow-up path, 2 if advanced — but never counted twice
    weak_rows = db_session.query(db_models.UserWeakArea).filter_by(
        user_id=session.user_id
    ).all()
    # Whatever happened, weak-area logging must have run at most once.
    assert len(weak_rows) <= 1


# ---------------------------------------------------------------------------
# Follow-up answer linked to parent question
# ---------------------------------------------------------------------------
def test_followup_is_persisted_as_child_of_parent_question(client, db_session):
    auth = register_and_login(client, "followup@example.com")
    seed_questions(db_session, questions=[("Tell me about python.", "python,decorators")])

    parent_id = start_interview(client, auth).json()["question_id"]

    # Answer that is neither gibberish nor the "too short" gate (needs
    # >=3 words, not a bare "yes/no/ok"-style response), off-topic
    # relative to the question's keywords, and short enough (<10 words)
    # to trigger followup_service's depth-based follow-up deterministically.
    res = client.post(
        "/interview/answer",
        json={"question_id": parent_id, "answer": "I am not fully sure about this"},
        headers={"Authorization": auth},
    )

    # (A) API response
    assert res.status_code == 200
    body = res.json()
    assert "follow_up" in body and body["follow_up"]
    followup_id = body["follow_up_question_id"]
    assert followup_id != parent_id

    # (B) DB state: the follow-up is its own row, correctly linked
    followup_row = db_session.query(db_models.InterviewQuestion).get(followup_id)
    assert followup_row is not None
    assert followup_row.parent_question_id == parent_id
    assert followup_row.is_followup is True

    parent_row = db_session.query(db_models.InterviewQuestion).get(parent_id)
    db_session.refresh(parent_row)
    assert parent_row.answer_text == "I am not fully sure about this"  # untouched by the follow-up

    # Answering the follow-up must NOT chain into a second follow-up
    # (V1 rule: max one follow-up per primary question).
    followup_answer_res = client.post(
        "/interview/answer",
        json={"question_id": followup_id, "answer": "still not sure"},
        headers={"Authorization": auth},
    )
    assert followup_answer_res.status_code == 200
    assert "follow_up" not in followup_answer_res.json() or not followup_answer_res.json().get("follow_up")
