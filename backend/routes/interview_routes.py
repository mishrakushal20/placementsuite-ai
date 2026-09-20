from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel

from db.database import SessionLocal
from db.models import User, InterviewSession, InterviewQuestion
from core.auth import get_current_user

from db.models import QuestionBank
from services.question_service import generate_question
from services.evaluation_service import evaluate_answer
from services.adaptive_engine import get_next_difficulty
from services.question_service import get_next_question
from services.followup_service import generate_followup
from services.resume_service import get_latest_resume, generate_resume_questions
from services.weakness_service import save_weak_area, extract_topic
from services.weakness_service import get_user_weak_areas, get_top_weak_topic
from services.validation_service import (
    is_gibberish,
    is_meaningless_answer
)



router = APIRouter(
    prefix="/interview",
    tags=["Interview"]
)


# 🔹 DB session
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# 🔹 Request models
class InterviewStart(BaseModel):
    role: str
    company: str
    difficulty: str = "easy"


class SubmitAnswer(BaseModel):
    question_id: int
    answer: str


# 🚀 Start Interview
@router.post("/start")
def start_interview(
    interview: InterviewStart,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):

    db_user = db.query(User).filter(User.email == current_user).first()

    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")

    # 🔥 create session
    new_session = InterviewSession(
        user_id=db_user.id,
        role=interview.role,
        company=interview.company,
        current_stage="intro",
        asked_questions=""
    )

    db.add(new_session)
    db.commit()
    db.refresh(new_session)

    # 🔥 resume + weakness
    resume = get_latest_resume(db, db_user.id)

    weak_areas = get_user_weak_areas(db, db_user.id)
    #top_topic = get_top_weak_topic(weak_areas)

    asked_questions = []

    # 🔥 ONLY SOMETIMES USE WEAK TOPIC
    use_weak_topic = (
        top_topic and
        len(weak_areas) >= 3
    )

    # 🔥 STEP 1 = weak topic
    if use_weak_topic:

        question_data = generate_question(
            db=db,
            role=interview.role,
            difficulty="medium",
            asked_questions=asked_questions,
            topic=top_topic
        )

        if question_data:
            question_text = question_data["question"]
            expected_keywords = question_data["keywords"]
            difficulty = question_data["difficulty"]

        else:
            question_text = f"Explain {top_topic} in detail."
            expected_keywords = None
            difficulty = "medium"

    # 🔥 STEP 2 = resume
    elif resume:

        questions = generate_resume_questions(resume.content)

        question_text = questions[0]

        expected_keywords = None
        difficulty = "medium"

    # 🔥 STEP 3 = normal DB
    else:

        question_data = generate_question(
            db=db,
            role=interview.role,
            difficulty=interview.difficulty,
            asked_questions=asked_questions
        )

        if not question_data:
            raise HTTPException(
                status_code=404,
                detail="No questions found"
            )

        question_text = question_data["question"]
        expected_keywords = question_data["keywords"]
        difficulty = question_data["difficulty"]

    # 🔥 save asked question
    new_session.asked_questions = question_text

    # 🔥 store question
    new_question = InterviewQuestion(
        session_id=new_session.id,
        question_text=question_text,
        expected_keywords=expected_keywords,
        difficulty=difficulty
    )

    db.add(new_question)

    db.commit()
    db.refresh(new_question)

    return {
        "message": "Interview session started",
        "session_id": new_session.id,
        "question_id": new_question.id,
        "question": question_text
    }


# 🧠 Submit Answer
@router.post("/answer")
def submit_answer(
    data: SubmitAnswer,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):

    # 🔍 GET QUESTION
    question = db.query(InterviewQuestion).filter(
        InterviewQuestion.id == data.question_id
    ).first()

    if not question:
        raise HTTPException(status_code=404, detail="Question not found")

    # 🧠 GET SESSION
    session = db.query(InterviewSession).filter(
        InterviewSession.id == question.session_id
    ).first()

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # 💾 SAVE ANSWER
    question.answer_text = data.answer

    # 🔥 GARBAGE DETECTION

    if is_gibberish(data.answer):

        session.failure_count += 1
        db.commit()

        return {
            "score": 0,
            "feedback": f"Your answer looks meaningless or random. Failed Attempts: {session.failure_count}/3",
            "completed": False,
            "question_id": question.id
        }

    if is_meaningless_answer(data.answer):

        session.failure_count += 1
        db.commit()

        return {
            "score": 1,
            "feedback": f"Your answer is too short. Failed Attempts: {session.failure_count}/3",
            "completed": False,
            "question_id": question.id
        }
    
    # 🧠 EVALUATE ANSWER
    score, feedback = evaluate_answer(
        data.answer,
        question.expected_keywords,
        question.difficulty
    )

    question.score = score

     # 🔥 RESET FAILURE COUNT IF GOOD ANSWER

    if score >= 5:
        session.failure_count = 0
        db.commit()

    # 🔥 WEAK AREA TRACKING
    if score < 5:

        topic = extract_topic(question.question_text)

        save_weak_area(
            db,
            session.user_id,
            topic,
            score
        )

    # 🧠 UPDATE CONTEXT MEMORY
    previous_context = session.context or ""

    new_context = (
        previous_context +
        f"\nQ: {question.question_text}\nA: {data.answer}"
    )

    session.context = new_context

        # 🔥 TOO MANY FAILURES

    if session.failure_count >= 3:

        session.failure_count = 0

        db.commit()

        # 🔥 fallback questions
        fallback_questions = db.query(QuestionBank).filter(
            QuestionBank.role == session.role
        ).all()

        if not fallback_questions:

            return {
                "score": score,
                "feedback": "No questions available",
                "completed": True
            }

        import random

        selected = random.choice(fallback_questions)

        # 🔥 save new question
        new_question = InterviewQuestion(
            session_id=session.id,
            question_text=selected.question_text,
            expected_keywords=selected.expected_keywords,
            difficulty=selected.difficulty,
            order_number=session.current_question + 1
        )

        db.add(new_question)

        session.current_question += 1

        db.commit()

        db.refresh(new_question)

        return {
            "score": score,
            "feedback": "You seem to be struggling with this topic. Let's switch to another question.",
            "next_question": selected.question_text,
            "next_question_id": new_question.id,
            "completed": False
        }

    db.commit()

    # 🔥 FOLLOW-UP LOGIC
    followup = generate_followup(
        data.answer,
        score,
        session.context
    )

    # 🔥 ONLY ASK FOLLOW-UP FOR WEAK ANSWERS
    if followup and score < 5:

        return {
            "score": score,
            "feedback": feedback,
            "follow_up": followup,
            "question_id": question.id,
            "completed": False
        }

    # 🔥 INTERVIEW COMPLETE CHECK
    if session.current_question >= session.total_questions:

        session.status = "completed"

        db.commit()

        return {
            "score": score,
            "feedback": feedback,
            "completed": True,
            "message": "Interview completed 🎉"
        }

    # 🔥 ADAPTIVE DIFFICULTY
    if score >= 8:
        next_difficulty = "hard"

    elif score >= 5:
        next_difficulty = "medium"

    else:
        next_difficulty = "easy"

    # 🔥 GET ASKED QUESTIONS
    asked_questions = []

    if session.asked_questions:

        asked_questions = session.asked_questions.split("|||")

    # 🔥 GET WEAK AREAS
    weak_areas = get_user_weak_areas(
        db,
        session.user_id
    )

    top_topic = get_top_weak_topic(weak_areas)

    use_topic = None

    # 🔥 SOMETIMES USE WEAK TOPIC
    import random

    if top_topic and random.randint(1, 3) == 1:
        use_topic = top_topic

    # 🔥 SMART NEXT QUESTION
    question_data = get_next_question(
        db=db,
        role=session.role,
        difficulty=next_difficulty,
        asked_questions=asked_questions,
        topic=use_topic
    )

    if not question_data:

        return {
            "score": score,
            "feedback": feedback,
            "completed": True,
            "message": "No more questions available"
        }

    # 🔥 SAVE NEXT QUESTION
    new_question = InterviewQuestion(
        session_id=session.id,
        question_text=question_data["question"],
        expected_keywords=question_data["keywords"],
        difficulty=question_data["difficulty"],
        order_number=session.current_question + 1
    )

    db.add(new_question)

    # 🔥 UPDATE MEMORY
    asked_questions.append(
        question_data["question"]
    )

    session.asked_questions = "|||".join(
        asked_questions
    )

    # 🔥 UPDATE SESSION
    session.current_question += 1

    db.commit()

    db.refresh(new_question)

    return {
        "score": score,
        "feedback": feedback,
        "next_question": question_data["question"],
        "next_question_id": new_question.id,
        "completed": False
    }

@router.post("/next")
def next_question(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):

    # 🔍 find session
    session = db.query(InterviewSession).filter(
        InterviewSession.id == session_id
    ).first()

    if not session:
        raise HTTPException(
            status_code=404,
            detail="Interview session not found"
        )

    # 🔥 interview complete
    if session.current_question >= session.total_questions:
        session.status = "completed"

        db.commit()

        return {
            "message": "Interview completed",
            "session_id": session.id
        }

    # 🔥 asked question memory
    asked_questions = []

    if session.asked_questions:
        asked_questions = session.asked_questions.split("|||")

    # 🔥 current difficulty
    difficulty = "easy"

    # 🔥 weak topic support
    topic = None

    if session.current_stage == "weak_area":
        topic = session.context

    # 🔥 generate next question
    question_data = generate_question(
        db=db,
        role=session.role,
        difficulty=difficulty,
        asked_questions=asked_questions,
        topic=topic
    )

    if not question_data:
        raise HTTPException(
            status_code=404,
            detail="No questions found"
        )

    # 🔥 save asked question memory
    asked_questions.append(question_data["question"])

    session.asked_questions = "|||".join(asked_questions)

    # 🔥 increase question counter
    session.current_question += 1

    # 🔥 save question
    new_question = InterviewQuestion(
        session_id=session.id,
        order_number=session.current_question,
        question_text=question_data["question"],
        expected_keywords=question_data["keywords"],
        difficulty=question_data["difficulty"]
    )

    db.add(new_question)

    db.commit()
    db.refresh(new_question)

    return {
        "session_id": session.id,
        "question_number": session.current_question,
        "question_id": new_question.id,
        "question": new_question.question_text,
        "difficulty": question_data["difficulty"]
    }

@router.get("/complete")
def complete_interview(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):

    session = db.query(InterviewSession).filter(
        InterviewSession.id == session_id
    ).first()

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    questions = db.query(InterviewQuestion).filter(
        InterviewQuestion.session_id == session_id
    ).all()

    if not questions:
        raise HTTPException(status_code=404, detail="No questions found")

    total_score = sum([q.score or 0 for q in questions])
    avg_score = total_score / len(questions)

    # 🧠 strong & weak areas
    strong = []
    weak = []

    for q in questions:
        if q.score >= 7:
            strong.append(q.question_text)
        else:
            weak.append(q.question_text)

    # 🎯 performance level
    if avg_score >= 8:
        level = "Advanced"
    elif avg_score >= 5:
        level = "Intermediate"
    else:
        level = "Beginner"

    # update session status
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