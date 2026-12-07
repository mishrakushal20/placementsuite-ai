from sqlalchemy import Column, Integer, String, ForeignKey, DateTime, Text, Boolean, Float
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

    # Phase 1: explicit parent-child linkage so a follow-up question is a
    # distinct, addressable row instead of silently overloading the
    # parent's question_id. Nullable = this is a primary question.
    parent_question_id = Column(
        Integer, ForeignKey("interview_questions.id"), nullable=True
    )
    is_followup = Column(Boolean, default=False, nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    session = relationship("InterviewSession", back_populates="questions")
    parent_question = relationship(
        "InterviewQuestion", remote_side=[id], backref="followups"
    )


# 🧠 Question Bank (AI question source)
class QuestionBank(Base):
    __tablename__ = "question_bank"

    id = Column(Integer, primary_key=True, index=True)

    role = Column(String, index=True)
    difficulty = Column(String)  # easy / medium / hard

    question_text = Column(Text, nullable=False)
    expected_keywords = Column(Text)

    # Question Engine Phase 3: structured, explicitly-assigned topic
    # metadata. Nullable, and MUST stay nullable -- NULL means "no
    # confidently-known topic", never a fabricated bucket like the
    # legacy "General". Populated only by the Phase 3 migration's
    # conservative, documented rule (see
    # db/migrations/0005_question_bank_topic.sql and
    # docs/QUESTION_ENGINE.md, "Topic taxonomy") or, going forward, by
    # whatever adds new QuestionBank rows -- there is still no
    # admin/seed path in this repo (see docs/QUESTION_ENGINE_PHASE3_AUDIT.md).
    # This is the AUTHORITATIVE topic source for question selection as
    # of Phase 3 -- see services/interview_engine.py's
    # _eligible_question_candidates, which reads this column directly
    # and no longer falls back to keyword-matching question_text for
    # QuestionBank rows.
    topic = Column(String, nullable=True, index=True)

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


# 🧾 Interview Transition Events (Phase 2 / InterviewEngine milestone)
#
# One row per state-machine decision InterviewEngine makes. This is a
# lightweight audit trail — not the full "Evidence System" the master
# documentation describes for later phases (that will carry structured
# evaluation evidence, missing concepts, etc.). This table only answers
# "what did the engine decide, when, and why" for the transitions it
# already owns: RETRY, FOLLOW_UP, NEXT_QUESTION, STAGE_TRANSITION,
# COMPLETED (see services/interview_engine.py TransitionType).
class InterviewTransitionEvent(Base):
    __tablename__ = "interview_transition_events"

    id = Column(Integer, primary_key=True, index=True)

    session_id = Column(Integer, ForeignKey("interview_sessions.id"), nullable=False)
    # The question this transition is about — the one just answered, or
    # the new one created by the transition. Nullable because a
    # pool-exhaustion COMPLETED transition has no question to point at.
    question_id = Column(Integer, ForeignKey("interview_questions.id"), nullable=True)

    previous_stage = Column(String, nullable=True)
    new_stage = Column(String, nullable=True)

    # RETRY / FOLLOW_UP / NEXT_QUESTION / STAGE_TRANSITION / COMPLETED
    transition_type = Column(String, nullable=False, index=True)
    reason = Column(Text, nullable=False)
    score = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    session = relationship("InterviewSession")
    question = relationship("InterviewQuestion")


# 🧾 Structured evaluation + evidence (Evaluation/Evidence Engine milestone)
#
# One AnswerEvaluation row per real evaluation performed (never created
# for gibberish/meaningless answers, since InterviewEngine never calls
# the evaluator for those — there's nothing to evaluate). Each
# evaluation has zero or more EvaluationEvidenceItem rows explaining
# what signals produced it. user_id/session_id/question_id are
# deliberately denormalized onto both tables (matching this codebase's
# existing UserWeakArea pattern) so ownership/isolation queries don't
# need a join.
class AnswerEvaluation(Base):
    __tablename__ = "answer_evaluations"

    id = Column(Integer, primary_key=True, index=True)

    user_id = Column(Integer, nullable=False, index=True)
    session_id = Column(Integer, ForeignKey("interview_sessions.id"), nullable=False)
    question_id = Column(Integer, ForeignKey("interview_questions.id"), nullable=False)

    strategy_name = Column(String, nullable=False)  # e.g. "LegacyEvaluationStrategy"
    overall_score = Column(Integer, nullable=False)
    confidence = Column(Float, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    session = relationship("InterviewSession")
    question = relationship("InterviewQuestion")
    evidence_items = relationship("EvaluationEvidenceItem", back_populates="evaluation")


class EvaluationEvidenceItem(Base):
    __tablename__ = "evaluation_evidence_items"

    id = Column(Integer, primary_key=True, index=True)

    evaluation_id = Column(Integer, ForeignKey("answer_evaluations.id"), nullable=False)
    user_id = Column(Integer, nullable=False, index=True)
    session_id = Column(Integer, ForeignKey("interview_sessions.id"), nullable=False)
    question_id = Column(Integer, ForeignKey("interview_questions.id"), nullable=False)

    evidence_type = Column(String, nullable=False)  # keyword_match / semantic_similarity / answer_length / topic_match / sentence_structure
    source = Column(String, nullable=False)          # e.g. "LegacyEvaluationStrategy"
    content = Column(Text, nullable=False)            # human-readable description
    value = Column(Float, nullable=True)
    confidence = Column(Float, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    evaluation = relationship("AnswerEvaluation", back_populates="evidence_items")


# 🧾 Evidence-backed weakness/strength signals (Weakness Tracking milestone)
#
# One row per (evaluation dimension, question) classification produced
# by services/weakness_classifier.py. This is deliberately additive and
# separate from the legacy UserWeakArea table above — UserWeakArea keeps
# powering existing endpoints unchanged (see docs/WEAKNESS_TRACKING.md
# for the compatibility approach). topic is nullable and left NULL
# whenever topic attribution is unknown/ambiguous — never a fabricated
# "General" bucket.
class WeaknessSignal(Base):
    __tablename__ = "weakness_signals"

    id = Column(Integer, primary_key=True, index=True)

    user_id = Column(Integer, nullable=False, index=True)
    session_id = Column(Integer, ForeignKey("interview_sessions.id"), nullable=False)
    question_id = Column(Integer, ForeignKey("interview_questions.id"), nullable=False)
    evaluation_id = Column(Integer, ForeignKey("answer_evaluations.id"), nullable=True)

    topic = Column(String, nullable=True, index=True)  # NULL = unknown/unattributed, never fabricated

    source = Column(String, nullable=False)            # concept_coverage / relevance / structure
    classification = Column(String, nullable=False)    # strength / weakness / neutral / unknown

    evidence_value = Column(Float, nullable=True)
    evidence_description = Column(Text, nullable=True)

    confidence = Column(Float, nullable=True)
    confidence_basis = Column(String, nullable=False, default="heuristic")

    reason = Column(Text, nullable=False)

    # "persistent" = eligible for cross-session topic-keyed aggregation;
    # "session" = recorded, but not aggregatable by topic (topic is NULL).
    persistence_scope = Column(String, nullable=False, default="session")

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    session = relationship("InterviewSession")
    question = relationship("InterviewQuestion")
    evaluation = relationship("AnswerEvaluation")