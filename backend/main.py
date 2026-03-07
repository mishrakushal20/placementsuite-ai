from fastapi import FastAPI, Depends, HTTPException
from pydantic import BaseModel
from security import hash_password, verify_password
from sqlalchemy.orm import Session
from datetime import timedelta
from auth import create_access_token, get_current_user

from database import engine, SessionLocal
from models import Base, User, InterviewSession, InterviewQuestion

app = FastAPI()

# 🔹 DB session
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# 🔹 Create tables
Base.metadata.create_all(bind=engine)


# 🔹 Pydantic Models
class UserRegister(BaseModel):
    name: str
    email: str
    password: str


class UserLogin(BaseModel):
    email: str
    password: str


class InterviewStart(BaseModel):
    role: str
    company: str


class SubmitAnswer(BaseModel):
    question_id: int
    answer: str


@app.get("/")
def home():
    return {"message": "PlacementSuite AI backend is running"}


# 🔹 Register
@app.post("/register")
def register(user: UserRegister, db: Session = Depends(get_db)):

    existing_user = db.query(User).filter(User.email == user.email).first()
    if existing_user:
        raise HTTPException(status_code=409, detail="Email already registered")

    hashed_password = hash_password(user.password)

    new_user = User(
        name=user.name,
        email=user.email,
        password=hashed_password
    )

    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    return {
        "message": "User registered successfully",
        "id": new_user.id,
        "email": new_user.email
    }


# 🔹 Login
@app.post("/login")
def login(user: UserLogin, db: Session = Depends(get_db)):

    db_user = db.query(User).filter(User.email == user.email).first()

    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")

    if not verify_password(user.password, db_user.password):
        raise HTTPException(status_code=401, detail="Incorrect password")

    access_token_expires = timedelta(minutes=30)

    access_token = create_access_token(
        data={"sub": db_user.email},
        expires_delta=access_token_expires
    )

    return {
        "access_token": access_token,
        "token_type": "bearer"
    }


# 🔹 Generate Question (Scalable)
def generate_question(role: str):
    role = role.lower()

    if "backend" in role:
        return {
            "question": "Explain the difference between REST and GraphQL.",
            "keywords": "rest,graphql,api,stateless,query"
        }
    elif "frontend" in role:
        return {
            "question": "What is Virtual DOM?",
            "keywords": "virtual dom,react,dom,performance"
        }
    else:
        return {
            "question": "Tell me about your technical strengths.",
            "keywords": "skills,experience,projects"
        }
    
# 🔹 Evaluate Answer (Keyword-based scoring) 
def evaluate_answer(answer: str, expected_keywords: str):
    keywords = [k.strip().lower() for k in expected_keywords.split(",")]

    answer_lower = answer.lower()

    matched_keywords = []
    missing_keywords = []

    for keyword in keywords:
        if keyword in answer_lower:
            matched_keywords.append(keyword)
        else:
            missing_keywords.append(keyword)

    # Score calculation (percentage based)
    if len(keywords) > 0:
        score = int((len(matched_keywords) / len(keywords)) * 10)
    else:
        score = 0

    # Feedback generation
    feedback = ""

    if score >= 8:
        feedback += "Excellent technical coverage. "
    elif score >= 5:
        feedback += "Decent answer. "
    else:
        feedback += "Answer needs improvement. "

    if matched_keywords:
        feedback += f"Covered concepts: {', '.join(matched_keywords)}. "

    if missing_keywords:
        feedback += f"Missing concepts: {', '.join(missing_keywords)}."

    return score, feedback


# 🔹 Start Interview
@app.post("/interview/start")
def start_interview(
    interview: InterviewStart,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):

    db_user = db.query(User).filter(User.email == current_user).first()

    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")

    new_session = InterviewSession(
        user_id=db_user.id,
        role=interview.role,
        company=interview.company
    )

    db.add(new_session)
    db.commit()
    db.refresh(new_session)

    question_data = generate_question(interview.role)

    new_question = InterviewQuestion(
        session_id=new_session.id,
        question_text=question_data["question"],
        expected_keywords=question_data["keywords"]
    )

    db.add(new_question)
    db.commit()
    db.refresh(new_question)

    return {
        "message": "Interview session started",
        "session_id": new_session.id,
        "role": new_session.role,
        "company": new_session.company,
        "status": new_session.status,
        "question": question_data["question"]
    }


# 🔹 Submit Answer (Smart Evaluation)
@app.post("/interview/answer")
def submit_answer(
    data: SubmitAnswer,
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):

    # Find question
    question = db.query(InterviewQuestion).filter(
        InterviewQuestion.id == data.question_id
    ).first()

    if not question:
        raise HTTPException(status_code=404, detail="Question not found")

    # Save answer
    question.answer_text = data.answer

    # Evaluate answer
    score, feedback = evaluate_answer(
        data.answer,
        question.expected_keywords
    )

    # Save score
    question.score = score

    db.commit()
    db.refresh(question)

    return {
        "message": "Answer evaluated successfully",
        "question_id": question.id,
        "score": score,
        "feedback": feedback
    }


# 🔹 Profile
@app.get("/profile")
def profile(current_user: str = Depends(get_current_user)):
    return {
        "message": "Welcome to your profile",
        "email": current_user
    }


