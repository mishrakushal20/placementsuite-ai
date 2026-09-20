from sqlalchemy import Column, Integer, String, ForeignKey, DateTime, Text
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from datetime import datetime

from db.database import Base


# 👤 User Table
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    password = Column(String, nullable=False)

    interviews = relationship("InterviewSession", back_populates="user")


# 🎤 Interview Session Table
class InterviewSession(Base):
    __tablename__ = "interview_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))

    role = Column(String)
    company = Column(String)

    status = Column(String, default="ongoing")

    total_questions = Column(Integer, default=5)
    current_question = Column(Integer, default=1)
    
    failure_count = Column(Integer, default=0)

    context = Column(Text, nullable=True)

    # 🔥 NEW
    current_stage = Column(String, default="intro")

    asked_topics = Column(Text, nullable=True)

    asked_questions = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="interviews")
    questions = relationship("InterviewQuestion", back_populates="session")


# ❓ Interview Questions (asked during interview)
class InterviewQuestion(Base):
    __tablename__ = "interview_questions"

    id = Column(Integer, primary_key=True, index=True)

    session_id = Column(Integer, ForeignKey("interview_sessions.id"))

    # 🔥 question order in interview
    order_number = Column(Integer)

    question_text = Column(String, nullable=False)
    expected_keywords = Column(Text, nullable=True)

    answer_text = Column(String, nullable=True)
    score = Column(Integer, nullable=True)

    # 🔥 NEW FIELD (IMPORTANT)
    difficulty = Column(String)   # easy / medium / hard

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    session = relationship("InterviewSession", back_populates="questions")


# 🧠 Question Bank (AI question source)
class QuestionBank(Base):
    __tablename__ = "question_bank"

    id = Column(Integer, primary_key=True, index=True)

    role = Column(String, index=True)
    difficulty = Column(String)  # easy / medium / hard

    question_text = Column(Text, nullable=False)
    expected_keywords = Column(Text)

class Resume(Base):
    __tablename__ = "resumes"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))

    file_name = Column(String)
    content = Column(Text)

    created_at = Column(DateTime, default=datetime.utcnow)
    user = relationship("User")

class UserWeakArea(Base):
    __tablename__ = "user_weak_areas"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer)
    topic = Column(String)
    score = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)