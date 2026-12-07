"""
Interview routes — thin API layer over InterviewEngine.

No business logic about what happens next in an interview lives here.
Every route does the same three things: authenticate/authorize, call
one InterviewEngine method, and serialize its InterviewTransitionResult
into the JSON shape the existing frontend already expects. See
services/interview_engine.py for the actual state machine.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional

from db.database import SessionLocal
from db.models import User
from core.auth import get_current_user

from services.interview_engine import (
    InterviewEngine,
    InterviewTransitionResult,
    TransitionType,
    EngineError,
    EngineErrorCode,
    get_owned_session,
)
from services.evaluation_models import EvaluationResult


router = APIRouter(
    prefix="/interview",
    tags=["Interview"]
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class InterviewStart(BaseModel):
    role: str
    company: str
    difficulty: str = "easy"


class SubmitAnswer(BaseModel):
    question_id: int
    answer: str


def _get_current_db_user(db: Session, email: str) -> User:
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def _raise_for_engine_error(e: EngineError):
    if e.code == EngineErrorCode.NOT_FOUND:
        raise HTTPException(status_code=404, detail=e.message)
    if e.code == EngineErrorCode.ALREADY_ANSWERED:
        raise HTTPException(status_code=409, detail=e.message)
    raise HTTPException(status_code=400, detail=e.message)  # pragma: no cover


def _serialize_evaluation(evaluation: Optional[EvaluationResult]) -> Optional[dict]:
    """Additive structured evaluation summary. This key is new in this
    milestone — existing consumers that only read "score"/"feedback"
    are unaffected; this is purely extra information for consumers that
    want it. See docs/EVALUATION_ENGINE.md."""
    if evaluation is None:
        return None

    return {
        "strategy": evaluation.strategy_name,
        "confidence": evaluation.confidence,
        "detected_concepts": evaluation.detected_concepts,
        "partially_detected_concepts": evaluation.partially_detected_concepts,
        "missing_concepts": evaluation.missing_concepts,
        "strengths": evaluation.strengths,
        "improvement_areas": evaluation.improvement_areas,
        "model_answer": evaluation.model_answer,
        "dimensions": {
            dim.value: {
                "status": score.status.value,
                "value": score.value,
                "rationale": score.rationale,
            }
            for dim, score in evaluation.dimensions.items()
        },
    }


def _serialize_transition(result: InterviewTransitionResult) -> dict:
    """Maps the engine's canonical result onto the exact JSON shapes the
    pre-InterviewEngine /interview/answer route returned, so the wire
    contract (and therefore the existing frontend and Phase 0/1 tests)
    does not change even though the implementation moved. The
    "evaluation" key (see _serialize_evaluation) is purely additive."""

    if result.transition_type == TransitionType.RETRY:
        return {
            "score": result.score,
            "feedback": result.feedback,
            "completed": False,
            "question_id": result.question_id,
        }

    if result.transition_type == TransitionType.FOLLOW_UP:
        body = {
            "score": result.score,
            "feedback": result.feedback,
            "follow_up": result.follow_up_text,
            "follow_up_question_id": result.follow_up_question_id,
            "parent_question_id": result.parent_question_id,
            "question_id": result.question_id,
            "completed": False,
        }
        evaluation = _serialize_evaluation(result.evaluation)
        if evaluation is not None:
            body["evaluation"] = evaluation
        return body

    if result.transition_type == TransitionType.NEXT_QUESTION:
        body = {
            "score": result.score,
            "feedback": result.feedback,
            "next_question": result.next_question_text,
            "next_question_id": result.next_question_id,
            "completed": False,
        }
        evaluation = _serialize_evaluation(result.evaluation)
        if evaluation is not None:
            body["evaluation"] = evaluation
        return body

    if result.transition_type == TransitionType.COMPLETED:
        body = {"completed": True}
        if result.score is not None:
            body["score"] = result.score
        if result.feedback is not None:
            body["feedback"] = result.feedback
        if result.message is not None:
            body["message"] = result.message
        if result.score is None and result.feedback is None and result.question_id is not None:
            # The "session already completed" safe-response case: no
            # evaluation happened, so give the caller back the question
            # id they asked about instead of score/feedback.
            body["question_id"] = result.question_id
        evaluation = _serialize_evaluation(result.evaluation)
        if evaluation is not None:
            body["evaluation"] = evaluation
        return body

    # STAGE_TRANSITION isn't surfaced via /answer in this milestone —
    # every current stage change happens as part of a COMPLETED
    # transition (see InterviewEngine._complete).
    return {"completed": result.completed}  # pragma: no cover


# 🚀 Start Interview
@router.post("/start")
def start_interview(
    interview: InterviewStart,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):
    db_user = _get_current_db_user(db, current_user)
    engine = InterviewEngine(db)

    try:
        result = engine.start(db_user, interview.role, interview.company, interview.difficulty)
    except EngineError as e:
        _raise_for_engine_error(e)

    return {
        "message": "Interview session started",
        "session_id": result.session_id,
        "question_id": result.next_question_id,
        "question": result.next_question_text,
    }


# 🧠 Submit Answer — the canonical interview transition endpoint.
@router.post("/answer")
def submit_answer(
    data: SubmitAnswer,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):
    db_user = _get_current_db_user(db, current_user)
    engine = InterviewEngine(db)

    try:
        result = engine.process_answer(db_user, data.question_id, data.answer)
    except EngineError as e:
        _raise_for_engine_error(e)

    return _serialize_transition(result)


@router.post("/next")
def next_question(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):
    """
    DEPRECATED: /interview/answer (via InterviewEngine) is the canonical
    interview-transition path. This route has zero known callers (see
    docs/PHASE0_PHASE1_REPORT.md, "Callers of /interview/next audit").

    It no longer contains its own state-machine logic — it delegates to
    InterviewEngine.legacy_advance_deprecated, the one place that logic
    now lives, so there is exactly one implementation of "pick a next
    question", not two competing ones.
    """
    import logging
    logging.getLogger("placementsuite.interview").warning(
        "Deprecated endpoint /interview/next called for session_id=%s.",
        session_id,
    )

    db_user = _get_current_db_user(db, current_user)
    engine = InterviewEngine(db)

    try:
        result = engine.legacy_advance_deprecated(db_user, session_id)
    except EngineError as e:
        _raise_for_engine_error(e)

    if result.completed:
        return {
            "message": result.message or "Interview completed",
            "session_id": result.session_id,
        }

    return {
        "session_id": result.session_id,
        "question_id": result.next_question_id,
        "question": result.next_question_text,
        "difficulty": result.next_question_difficulty,
    }


@router.get("/sessions")
def list_sessions(
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):
    """The signed-in user's interview history, newest first. Powers the
    dashboard; read-only, no state transitions."""
    from db.models import InterviewSession, InterviewQuestion

    db_user = _get_current_db_user(db, current_user)
    sessions = (
        db.query(InterviewSession)
        .filter(InterviewSession.user_id == db_user.id)
        .order_by(InterviewSession.id.desc())
        .limit(50)
        .all()
    )

    result = []
    for s in sessions:
        scored = [
            q.score for q in db.query(InterviewQuestion)
            .filter(InterviewQuestion.session_id == s.id).all()
            if q.score is not None
        ]
        result.append({
            "session_id": s.id,
            "role": s.role,
            "company": s.company,
            "status": s.status,
            "answered": len(scored),
            "average_score": round(sum(scored) / len(scored), 2) if scored else None,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        })
    return {"sessions": result}


@router.get("/session/{session_id}")
def session_detail(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):
    """Question-by-question review of one of the user's own sessions."""
    from db.models import InterviewQuestion

    db_user = _get_current_db_user(db, current_user)
    try:
        session = get_owned_session(db, session_id, db_user.id)
    except EngineError as e:
        _raise_for_engine_error(e)

    questions = (
        db.query(InterviewQuestion)
        .filter(InterviewQuestion.session_id == session_id)
        .order_by(InterviewQuestion.id.asc())
        .all()
    )
    return {
        "session_id": session.id,
        "role": session.role,
        "company": session.company,
        "status": session.status,
        "total_questions": session.total_questions,
        "questions": [
            {
                "question_id": q.id,
                "question": q.question_text,
                "answer": q.answer_text,
                "score": q.score,
                "difficulty": q.difficulty,
                "is_followup": bool(q.is_followup),
            }
            for q in questions
        ],
    }


@router.get("/complete")
def complete_interview(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):
    """
    Report retrieval, not a state transition — left as Phase 1 (with its
    ownership check and scored-questions-only fix) rather than folded
    into InterviewEngine. Report generation belongs to ReportService per
    the documented service boundaries; this inline version is flagged as
    remaining technical debt in docs/PHASE2_INTERVIEW_ENGINE_REPORT.md.
    """
    from db.models import InterviewQuestion  # local import: report-only concern

    db_user = _get_current_db_user(db, current_user)

    try:
        session = get_owned_session(db, session_id, db_user.id)
    except EngineError as e:
        _raise_for_engine_error(e)

    questions = db.query(InterviewQuestion).filter(
        InterviewQuestion.session_id == session_id
    ).all()

    if not questions:
        raise HTTPException(status_code=404, detail="No questions found")

    scored_questions = [q for q in questions if q.score is not None]

    total_score = sum(q.score for q in scored_questions)
    avg_score = (
        total_score / len(scored_questions) if scored_questions else 0
    )

    strong = []
    weak = []

    for q in scored_questions:
        if q.score >= 7:
            strong.append(q.question_text)
        else:
            weak.append(q.question_text)

    if avg_score >= 8:
        level = "Advanced"
    elif avg_score >= 5:
        level = "Intermediate"
    else:
        level = "Beginner"

    session.status = "completed"
    db.commit()

    return {
        "session_id": session_id,
        "total_score": total_score,
        "average_score": round(avg_score, 2),
        "performance_level": level,
        "strong_areas": strong,
        "weak_areas": weak
    }
