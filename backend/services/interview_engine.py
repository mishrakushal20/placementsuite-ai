"""
InterviewEngine — the single authoritative owner of interview state
transitions.

Every decision about what happens next in an interview (retry, follow-up,
next question, stage change, completion) is made here and nowhere else.
Other services (ValidationService, EvaluationService, QuestionService,
FollowupService, WeaknessService) are pure proposers/utilities: they
answer "is this valid", "how good is this answer", "what question could
come next", "what follow-up could we ask", "record this weakness" — but
none of them are allowed to decide whether the interview actually moves.
That decision, and the corresponding database writes, happen only here.

This module intentionally does NOT change any of those services'
internal algorithms (keyword/similarity scoring, fixed difficulty
thresholds, keyword-table follow-ups). This milestone is about who
*orchestrates* the transitions, not what those simplistic
implementations decide — that is explicitly future work (the
Question Engine / Evaluation Engine / Difficulty Policy milestones).
"""

import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List

from sqlalchemy import update, func
from sqlalchemy.orm import Session

from db.models import (
    User,
    InterviewSession,
    InterviewQuestion,
    QuestionBank,
    InterviewTransitionEvent,
    UserWeakArea,
    AnswerEvaluation,
    EvaluationEvidenceItem,
    WeaknessSignal,
)
from core.config import ENABLE_WEAK_TOPIC_ROUTING, ENABLE_WEAKNESS_AWARE_SELECTION

from services.validation_service import is_gibberish, is_meaningless_answer
from services.evaluation_service import evaluate
from services.evaluation_models import EvaluationResult, DimensionName
from services.question_service import generate_question, get_next_question
from services.followup_service import generate_followup
from services.resume_service import get_latest_resume, generate_resume_questions
from services.weakness_service import (
    save_weak_area,
    extract_topic,
    get_user_weak_areas,
    get_top_weak_topic,
)
from services.weakness_classifier import WeaknessClassifier, resolve_conservative_topic
from services.difficulty_policy import (
    DifficultyPolicy,
    PerformanceSignals,
    DifficultyLevel,
)
from services.question_selection_policy import (
    QuestionSelectionPolicy,
    QuestionSelectionContext,
    QuestionCandidate,
    SelectionStrategy,
)


# ---------------------------------------------------------------------------
# Transition contract
# ---------------------------------------------------------------------------

class TransitionType(str, Enum):
    RETRY = "RETRY"
    FOLLOW_UP = "FOLLOW_UP"
    NEXT_QUESTION = "NEXT_QUESTION"
    # Reserved for the multi-stage interview planner (Question Engine
    # milestone). The current single-stage flow only ever moves a
    # session's stage from "intro" to "completed", which is represented
    # as a COMPLETED transition (see _record_event) rather than a
    # separate STAGE_TRANSITION — there is no intermediate stage to
    # transition through yet. This member exists so callers/tests can
    # already depend on the full enum shape the documentation specifies.
    STAGE_TRANSITION = "STAGE_TRANSITION"
    COMPLETED = "COMPLETED"


class EngineErrorCode(str, Enum):
    NOT_FOUND = "NOT_FOUND"
    ALREADY_ANSWERED = "ALREADY_ANSWERED"


class EngineError(Exception):
    """Raised for conditions the route layer must translate into an HTTP
    status: NOT_FOUND -> 404, ALREADY_ANSWERED -> 409."""

    def __init__(self, code: EngineErrorCode, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class InterviewTransitionResult:
    """Everything a caller (an API route, or a test) needs to know about
    one engine decision. This is the one and only shape InterviewEngine
    methods return — routes serialize it into whatever JSON shape the
    existing API contract expects (see routes/interview_routes.py
    `_serialize_transition`), so the wire format can stay stable even as
    this contract grows.
    """

    transition_type: TransitionType
    reason: str
    session_id: int
    completed: bool = False

    score: Optional[int] = None
    feedback: Optional[str] = None

    # The question this transition was about (the one just answered, or
    # the one a safe/idempotent response refers back to).
    question_id: Optional[int] = None

    next_question_id: Optional[int] = None
    next_question_text: Optional[str] = None
    next_question_difficulty: Optional[str] = None

    follow_up_question_id: Optional[int] = None
    follow_up_text: Optional[str] = None
    parent_question_id: Optional[int] = None

    message: Optional[str] = None

    # The full structured evaluation for the answer this transition is
    # about, when a real evaluation was performed (None for RETRY
    # transitions, since InterviewEngine never calls the evaluator for
    # gibberish/meaningless answers — there's nothing to evaluate).
    evaluation: Optional[EvaluationResult] = None


# ---------------------------------------------------------------------------
# Ownership helpers
#
# Moved here (from routes/interview_routes.py) so every entry point that
# needs to check "does this resource belong to this user" — the engine's
# own methods, and the still-deprecated /interview/next and
# /interview/complete routes — shares exactly one implementation. Both
# raise EngineError(NOT_FOUND) for both "doesn't exist" and "exists but
# isn't yours", so a caller can't use the error to enumerate valid IDs.
# ---------------------------------------------------------------------------

def get_owned_session(db: Session, session_id: int, user_id: int) -> InterviewSession:
    session = db.query(InterviewSession).filter(
        InterviewSession.id == session_id
    ).first()

    if not session or session.user_id != user_id:
        raise EngineError(EngineErrorCode.NOT_FOUND, "Interview session not found")

    return session


def get_owned_question(db: Session, question_id: int, user_id: int):
    question = db.query(InterviewQuestion).filter(
        InterviewQuestion.id == question_id
    ).first()

    if not question:
        raise EngineError(EngineErrorCode.NOT_FOUND, "Question not found")

    session = db.query(InterviewSession).filter(
        InterviewSession.id == question.session_id
    ).first()

    if not session or session.user_id != user_id:
        raise EngineError(EngineErrorCode.NOT_FOUND, "Question not found")

    return question, session


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------

class InterviewEngine:
    """Owns every interview state transition. One instance per request,
    constructed with the request's DB session."""

    def __init__(self, db: Session):
        self.db = db
        # DifficultyPolicy is a pure, stateless decision component — one
        # instance is fine to share across calls. InterviewEngine calls
        # it, records its decision, and acts on it; it never contains
        # the policy formula itself. See services/difficulty_policy.py.
        self._difficulty_policy = DifficultyPolicy()
        # WeaknessClassifier is pure/stateless like DifficultyPolicy —
        # InterviewEngine calls it, persists its decisions, and never
        # lets it influence a transition. See services/weakness_classifier.py.
        self._weakness_classifier = WeaknessClassifier()
        # QuestionSelectionPolicy is pure/stateless like the other
        # policies — InterviewEngine gathers eligible QuestionBank
        # candidates, builds the context, calls select(), and acts on
        # the decision. See services/question_selection_policy.py.
        self._question_selection_policy = QuestionSelectionPolicy()

    # ------------------------------------------------------------------
    # Start
    # ------------------------------------------------------------------

    def start(
        self,
        user: User,
        role: str,
        company: str,
        difficulty: str = "easy",
    ) -> InterviewTransitionResult:
        new_session = InterviewSession(
            user_id=user.id,
            role=role,
            company=company,
            current_stage="intro",
            asked_questions="",
        )
        self.db.add(new_session)
        self.db.commit()
        self.db.refresh(new_session)

        resume = get_latest_resume(self.db, user.id)
        weak_areas = get_user_weak_areas(self.db, user.id)
        top_topic = get_top_weak_topic(weak_areas)

        asked_questions: List[str] = []

        # See routes/interview_routes.py history: weak-topic routing is
        # disabled by default (Phase 1) so the baseline stays
        # deterministic until it's a tested policy.
        use_weak_topic = (
            ENABLE_WEAK_TOPIC_ROUTING and top_topic and len(weak_areas) >= 3
        )

        if use_weak_topic:
            question_data = generate_question(
                db=self.db,
                role=role,
                difficulty="medium",
                asked_questions=asked_questions,
                topic=top_topic,
            )
            if question_data:
                question_text = question_data["question"]
                expected_keywords = question_data["keywords"]
                q_difficulty = question_data["difficulty"]
            else:
                question_text = f"Explain {top_topic} in detail."
                expected_keywords = None
                q_difficulty = "medium"

        elif resume:
            questions = generate_resume_questions(resume.content)
            question_text = questions[0]
            expected_keywords = None
            q_difficulty = "medium"

        else:
            # Deterministic selection (Question Engine milestone) —
            # replaces the old random.choice-based generate_question()
            # call for this, the default/no-resume/no-weak-topic path.
            candidates = self._eligible_question_candidates(role, difficulty)
            context = QuestionSelectionContext(
                session_id=new_session.id,
                role=role,
                stage=new_session.current_stage,
                current_difficulty=difficulty,
                asked_question_texts=asked_questions,
            )
            selection = self._question_selection_policy.select(context, candidates)

            if selection.selected_question_id is None:
                raise EngineError(EngineErrorCode.NOT_FOUND, "No questions found")

            selected_row = self.db.query(QuestionBank).get(selection.selected_question_id)

            question_text = selected_row.question_text
            expected_keywords = selected_row.expected_keywords
            q_difficulty = selected_row.difficulty

        new_session.asked_questions = question_text

        new_question = InterviewQuestion(
            session_id=new_session.id,
            question_text=question_text,
            expected_keywords=expected_keywords,
            difficulty=q_difficulty,
            order_number=1,
        )
        self.db.add(new_question)
        self.db.commit()
        self.db.refresh(new_question)

        self._record_event(
            new_session,
            new_question,
            TransitionType.NEXT_QUESTION,
            "Interview started; first primary question selected.",
        )

        return InterviewTransitionResult(
            transition_type=TransitionType.NEXT_QUESTION,
            reason="Interview started.",
            session_id=new_session.id,
            next_question_id=new_question.id,
            next_question_text=question_text,
            next_question_difficulty=q_difficulty,
            completed=False,
        )

    # ------------------------------------------------------------------
    # The canonical answer flow
    # ------------------------------------------------------------------

    def process_answer(
        self,
        user: User,
        question_id: int,
        answer_text: str,
    ) -> InterviewTransitionResult:
        """
        POST /interview/answer -> here.

        Validation -> Evaluation -> evidence/result classification ->
        follow-up decision OR next primary question -> difficulty/stage
        decision -> persist transition -> return canonical state.
        """

        question, session = get_owned_question(self.db, question_id, user.id)

        # Item 12: state already completed -> safe, deterministic
        # response. Checked BEFORE claiming the question, so a stray
        # request against an already-finished session can't mutate
        # anything.
        if session.status == "completed":
            return InterviewTransitionResult(
                transition_type=TransitionType.COMPLETED,
                reason="Session already completed; answer not processed.",
                session_id=session.id,
                completed=True,
                question_id=question.id,
                message="This interview session is already completed.",
            )

        # ── Atomic claim ────────────────────────────────────────────
        # A single conditional UPDATE is atomic on both SQLite and
        # Postgres: if two requests race to answer the same question,
        # only the first one's WHERE clause (answer_text IS NULL)
        # matches. This is what makes "repeated submission" and
        # "concurrent submission" safe without relying on row locks
        # that behave differently across databases.
        claim_result = self.db.execute(
            update(InterviewQuestion)
            .where(
                InterviewQuestion.id == question.id,
                InterviewQuestion.answer_text.is_(None),
            )
            .values(answer_text=answer_text)
        )
        self.db.commit()

        if claim_result.rowcount == 0:
            raise EngineError(
                EngineErrorCode.ALREADY_ANSWERED,
                "This question has already been answered.",
            )

        self.db.refresh(question)

        # ── Validation (ValidationService proposes; engine decides RETRY) ──
        if is_gibberish(answer_text):
            session.failure_count += 1
            self.db.commit()
            self._record_event(
                session, question, TransitionType.RETRY,
                "Answer detected as gibberish.",
            )
            return InterviewTransitionResult(
                transition_type=TransitionType.RETRY,
                reason="Answer detected as gibberish.",
                session_id=session.id,
                score=0,
                feedback=(
                    f"Your answer looks meaningless or random. "
                    f"Failed Attempts: {session.failure_count}/3"
                ),
                completed=False,
                question_id=question.id,
            )

        if is_meaningless_answer(answer_text):
            session.failure_count += 1
            self.db.commit()
            self._record_event(
                session, question, TransitionType.RETRY,
                "Answer too short/meaningless.",
            )
            return InterviewTransitionResult(
                transition_type=TransitionType.RETRY,
                reason="Answer too short/meaningless.",
                session_id=session.id,
                score=1,
                feedback=(
                    f"Your answer is too short. "
                    f"Failed Attempts: {session.failure_count}/3"
                ),
                completed=False,
                question_id=question.id,
            )

        # ── Evaluation (EvaluationService proposes a structured result;
        # engine decides what it means for the interview) ──
        evaluation = evaluate(
            answer_text,
            question.expected_keywords,
            question.difficulty,
            question_text=question.question_text,
        )
        score = evaluation.overall_score
        feedback = evaluation.feedback
        question.score = score

        eval_row = self._persist_evaluation(session, question, evaluation)
        self._record_weakness_signals(session, question, evaluation, eval_row)

        if score >= 5:
            session.failure_count = 0
        else:
            # WeaknessService updates performance data — it does not
            # decide anything about interview flow.
            topic = extract_topic(question.question_text)
            save_weak_area(self.db, session.user_id, topic, score)

        previous_context = session.context or ""
        session.context = (
            previous_context + f"\nQ: {question.question_text}\nA: {answer_text}"
        )

        # ── Retry-by-topic-switch after repeated failures ──
        if session.failure_count >= 3:
            session.failure_count = 0
            self.db.commit()
            return self._select_fallback_question(session, score, feedback, evaluation)

        self.db.commit()

        # ── Follow-up decision ──
        # FollowupService only proposes text; the engine decides whether
        # to actually ask it, and enforces the V1 rule (max one
        # follow-up per primary question) by refusing to even ask
        # FollowupService when the question just answered is itself
        # already a follow-up.
        followup_text = None
        if not question.is_followup:
            followup_text = generate_followup(answer_text, score, session.context)

        if followup_text and score < 5:
            return self._create_followup(session, question, score, feedback, followup_text, evaluation)

        # ── Completion check ──
        if session.current_question >= session.total_questions:
            return self._complete(session, "Reached configured question count.", score, feedback,
                                   message="Interview completed 🎉", evaluation=evaluation)

        # ── Next primary question ──
        return self._select_next_question(session, question, score, feedback, evaluation)

    # ------------------------------------------------------------------
    # Legacy /interview/next support
    #
    # Kept ONLY so the deprecated route has something to call that is
    # not its own parallel state machine. This performs exactly what
    # the pre-Phase-2 /next endpoint did (fixed "easy" difficulty, no
    # adaptive logic, no evaluation — it never took an answer), but now
    # lives here as the one place that logic exists, and now writes the
    # same transition-event audit trail every other path writes.
    # ------------------------------------------------------------------

    def legacy_advance_deprecated(self, user: User, session_id: int) -> InterviewTransitionResult:
        session = get_owned_session(self.db, session_id, user.id)

        if session.current_question >= session.total_questions:
            return self._complete(
                session, "Legacy /interview/next: question count reached.",
                score=None, feedback=None, message="Interview completed",
            )

        asked_questions = self._asked_questions(session)

        question_data = generate_question(
            db=self.db,
            role=session.role,
            difficulty="easy",
            asked_questions=asked_questions,
            topic=None,
        )

        if not question_data:
            raise EngineError(EngineErrorCode.NOT_FOUND, "No questions found")

        asked_questions.append(question_data["question"])
        session.asked_questions = "|||".join(asked_questions)
        session.current_question += 1

        new_question = InterviewQuestion(
            session_id=session.id,
            order_number=session.current_question,
            question_text=question_data["question"],
            expected_keywords=question_data["keywords"],
            difficulty=question_data["difficulty"],
        )
        self.db.add(new_question)
        self.db.commit()
        self.db.refresh(new_question)

        self._record_event(
            session, new_question, TransitionType.NEXT_QUESTION,
            "Legacy /interview/next call (deprecated endpoint).",
        )

        return InterviewTransitionResult(
            transition_type=TransitionType.NEXT_QUESTION,
            reason="Legacy /interview/next call.",
            session_id=session.id,
            next_question_id=new_question.id,
            next_question_text=new_question.question_text,
            next_question_difficulty=question_data["difficulty"],
            completed=False,
        )

    # ------------------------------------------------------------------
    # Internal transition implementations
    # ------------------------------------------------------------------

    def _select_fallback_question(self, session, score, feedback, evaluation=None) -> InterviewTransitionResult:
        """After 3 consecutive failures: switch to a different question
        on the same role, rather than continuing to hammer the same
        topic. This does NOT do adaptive difficulty selection — it's
        the pre-existing "struggling" escape hatch, relocated unchanged."""

        asked_questions = self._asked_questions(session)

        candidates = self.db.query(QuestionBank).filter(
            QuestionBank.role == session.role
        ).all()
        candidates = [q for q in candidates if q.question_text not in asked_questions]

        if not candidates:
            return self._complete(
                session, "Question pool exhausted during failure-fallback.",
                score, feedback="No questions available", evaluation=evaluation,
            )

        selected = random.choice(candidates)

        new_question = InterviewQuestion(
            session_id=session.id,
            question_text=selected.question_text,
            expected_keywords=selected.expected_keywords,
            difficulty=selected.difficulty,
            order_number=session.current_question + 1,
        )
        self.db.add(new_question)

        session.current_question += 1
        asked_questions.append(selected.question_text)
        session.asked_questions = "|||".join(asked_questions)

        self.db.commit()
        self.db.refresh(new_question)

        self._record_event(
            session, new_question, TransitionType.NEXT_QUESTION,
            "Switched question after repeated failures.",
            score=score,
        )

        return InterviewTransitionResult(
            transition_type=TransitionType.NEXT_QUESTION,
            reason="Switched question after repeated failures.",
            session_id=session.id,
            score=score,
            feedback="You seem to be struggling with this topic. Let's switch to another question.",
            next_question_id=new_question.id,
            next_question_text=new_question.question_text,
            next_question_difficulty=new_question.difficulty,
            completed=False,
            evaluation=evaluation,
        )

    def _create_followup(self, session, parent_question, score, feedback, followup_text, evaluation=None) -> InterviewTransitionResult:
        followup_question = InterviewQuestion(
            session_id=session.id,
            parent_question_id=parent_question.id,
            is_followup=True,
            question_text=followup_text,
            expected_keywords=None,
            difficulty=parent_question.difficulty,
            order_number=parent_question.order_number,
        )
        self.db.add(followup_question)
        self.db.commit()
        self.db.refresh(followup_question)

        self._record_event(
            session, followup_question, TransitionType.FOLLOW_UP,
            "Weak answer triggered a follow-up.",
            score=score,
        )

        return InterviewTransitionResult(
            transition_type=TransitionType.FOLLOW_UP,
            reason="Weak answer triggered a follow-up.",
            session_id=session.id,
            score=score,
            feedback=feedback,
            follow_up_question_id=followup_question.id,
            follow_up_text=followup_text,
            parent_question_id=parent_question.id,
            question_id=parent_question.id,
            completed=False,
            evaluation=evaluation,
        )

    def _select_next_question(self, session, question, score, feedback, evaluation=None) -> InterviewTransitionResult:
        # InterviewEngine's job here is exactly three steps: collect
        # evidence, ask the policy, act on the decision. The formula
        # for *how* score/history/topic turn into a difficulty lives
        # entirely in DifficultyPolicy — this method never inlines a
        # threshold again.
        signals = self._collect_difficulty_signals(session, question, score, evaluation)
        decision = self._difficulty_policy.decide(signals)
        next_difficulty = decision.target_difficulty.value

        asked_questions = self._asked_questions(session)

        weak_areas = get_user_weak_areas(self.db, session.user_id)
        top_topic = get_top_weak_topic(weak_areas)
        use_topic = top_topic if (ENABLE_WEAK_TOPIC_ROUTING and top_topic) else None

        if use_topic:
            # Legacy weak-topic routing (disabled by default since Phase
            # 1) — left on its existing, untouched code path rather than
            # folded into the new policy, so this milestone doesn't
            # change the behavior of a flag it wasn't asked to touch.
            question_data = get_next_question(
                db=self.db,
                role=session.role,
                difficulty=next_difficulty,
                asked_questions=asked_questions,
                topic=use_topic,
            )
            if not question_data:
                return self._complete(
                    session, "No more eligible questions for this role/difficulty.",
                    score, feedback, message="No more questions available", evaluation=evaluation,
                )
            selected_question_text = question_data["question"]
            selected_expected_keywords = question_data["keywords"]
            selected_difficulty = question_data["difficulty"]
            selection_reason = f"Adaptive difficulty selection ({next_difficulty})."
        else:
            # Deterministic selection (Question Engine milestone) — the
            # default, currently-exercised path.
            candidates = self._eligible_question_candidates(session.role, next_difficulty)
            weak_topics = self._sufficiently_weak_topics(session.user_id)

            # Question Engine Phase 2 — opt-in weakness-aware selection.
            # Off by default (see core/config.py): when disabled,
            # preferred_topic is always None and behavior is byte-for-
            # byte identical to Phase 1. When enabled AND sufficient,
            # evidence-backed weakness evidence exists for at least one
            # topic, the FIRST topic (sorted — see
            # _sufficiently_weak_topics) is passed as a PREFERENCE only.
            # QuestionSelectionPolicy decides what to do with it —
            # InterviewEngine never filters/excludes anything itself,
            # and the policy's own fallback (see
            # services/question_selection_policy.py) guarantees this can
            # never cause a failure when an ordinary eligible question
            # exists.
            preferred_topic = (
                weak_topics[0]
                if (ENABLE_WEAKNESS_AWARE_SELECTION and weak_topics)
                else None
            )

            context = QuestionSelectionContext(
                session_id=session.id,
                role=session.role,
                stage=session.current_stage,
                current_difficulty=next_difficulty,
                asked_question_texts=asked_questions,
                topic_hint=resolve_conservative_topic(question.question_text),
                weak_topics=weak_topics,
                preferred_topic=preferred_topic,
            )
            selection = self._question_selection_policy.select(context, candidates)

            if selection.selected_question_id is None:
                return self._complete(
                    session, "No more eligible questions for this role/difficulty.",
                    score, feedback, message="No more questions available", evaluation=evaluation,
                )

            selected_row = self.db.query(QuestionBank).get(selection.selected_question_id)
            selected_question_text = selected_row.question_text
            selected_expected_keywords = selected_row.expected_keywords
            selected_difficulty = selected_row.difficulty

            # Observability: make the recorded reason distinguish the
            # four possible outcomes without a new event system —
            # SelectionStrategy already carries exactly this
            # distinction, so this just surfaces it into the same
            # transition-event reason string Phase 1 already writes.
            if not ENABLE_WEAKNESS_AWARE_SELECTION:
                selection_label = "weakness-aware selection disabled"
            elif selection.strategy == SelectionStrategy.TOPIC_MATCHED:
                selection_label = f"weakness-preferred topic '{preferred_topic}' matched"
            elif preferred_topic:
                selection_label = f"weakness-preferred topic '{preferred_topic}' had no eligible match, fell back"
            else:
                selection_label = "no sufficiently-weak topic, normal selection"

            selection_reason = (
                f"{decision.reason} [decision={decision.decision.value}, "
                f"confidence={decision.confidence}] | Selection ({selection_label}): {selection.reason}"
            )

        new_question = InterviewQuestion(
            session_id=session.id,
            question_text=selected_question_text,
            expected_keywords=selected_expected_keywords,
            difficulty=selected_difficulty,
            order_number=session.current_question + 1,
        )
        self.db.add(new_question)

        asked_questions.append(selected_question_text)
        session.asked_questions = "|||".join(asked_questions)
        session.current_question += 1

        self.db.commit()
        self.db.refresh(new_question)

        # One event carries the full difficulty + selection decision —
        # not a second, duplicate event.
        self._record_event(
            session, new_question, TransitionType.NEXT_QUESTION,
            selection_reason,
            score=score,
        )

        return InterviewTransitionResult(
            transition_type=TransitionType.NEXT_QUESTION,
            reason=selection_reason,
            session_id=session.id,
            score=score,
            feedback=feedback,
            next_question_id=new_question.id,
            next_question_text=new_question.question_text,
            next_question_difficulty=new_question.difficulty,
            completed=False,
            evaluation=evaluation,
        )

    def _complete(self, session, reason, score, feedback, message=None, evaluation=None) -> InterviewTransitionResult:
        session.status = "completed"
        self.db.commit()

        self._record_event(
            session, None, TransitionType.COMPLETED, reason,
            new_stage="completed", score=score,
        )

        return InterviewTransitionResult(
            transition_type=TransitionType.COMPLETED,
            reason=reason,
            session_id=session.id,
            completed=True,
            score=score,
            feedback=feedback,
            message=message,
            evaluation=evaluation,
        )

    # ------------------------------------------------------------------
    # Small internal utilities (not services — these are pure
    # bookkeeping, not decisions delegated elsewhere)
    # ------------------------------------------------------------------

    @staticmethod
    def _asked_questions(session: InterviewSession) -> List[str]:
        if session.asked_questions:
            return session.asked_questions.split("|||")
        return []

    def _eligible_question_candidates(self, role: str, difficulty: str) -> List[QuestionCandidate]:
        """Gathers QuestionBank rows using the exact same role/difficulty
        eligibility rule question_service.py has always used (role
        ILIKE match, exact difficulty match), and converts them into
        read-only QuestionCandidate objects for QuestionSelectionPolicy.
        This is the ONLY place this milestone touches the database for
        selection purposes — the policy itself never queries anything.

        Question Engine Phase 3: `QuestionCandidate.topic` now comes
        directly from the structured `QuestionBank.topic` column —
        that column is the AUTHORITATIVE topic source for selection.
        `resolve_conservative_topic(row.question_text)` is deliberately
        NOT used here any more (it was, in Phase 1/2); a `QuestionBank`
        row with `topic IS NULL` means "no confidently-known topic" and
        stays `None` exactly as given — never silently re-derived from
        text, and never defaulted to a fabricated bucket. See
        docs/QUESTION_ENGINE.md, "Authoritative topic source (Phase 3)".
        `resolve_conservative_topic()` keeps its other, unrelated
        purpose: resolving the topic of the *answered* question for
        `WeaknessSignal.topic` (see `_record_weakness_signals` below),
        which has nothing to do with `QuestionBank` rows.
        """
        rows = self.db.query(QuestionBank).filter(
            QuestionBank.role.ilike(f"%{role}%"),
            QuestionBank.difficulty == difficulty,
        ).all()

        return [
            QuestionCandidate(
                id=row.id,
                question_text=row.question_text,
                expected_keywords=row.expected_keywords,
                difficulty=row.difficulty,
                topic=row.topic,
            )
            for row in rows
        ]

    def _sufficiently_weak_topics(self, user_id: int, minimum_signals: int = 2) -> List[str]:
        """Minimal, documented aggregation over WeaknessSignal: a topic
        only qualifies once at least `minimum_signals` independent
        ANSWERS (not dimension-rows — a single answer can produce
        multiple WEAKNESS rows for the same topic, one per dimension,
        e.g. both concept_coverage and relevance) have produced a
        WEAKNESS classification for it. Counting distinct question_id
        is what makes "independent" mean something real here — counting
        raw rows would let one weak answer alone satisfy a threshold of
        2 simply because two of its dimensions were both weak.

        Deliberately NOT a mastery model: no recency weighting, no
        decay, no distinction between "still weak" and "was weak once,
        now improved". See docs/QUESTION_ENGINE.md, "Weakness-signal
        usage", for why this stays this simple in V1 and is surfaced as
        evidence only, without yet biasing selection.
        """
        rows = (
            self.db.query(
                WeaknessSignal.topic,
                func.count(func.distinct(WeaknessSignal.question_id)).label("weak_answer_count"),
            )
            .filter(
                WeaknessSignal.user_id == user_id,
                WeaknessSignal.classification == "weakness",
                WeaknessSignal.topic.isnot(None),
            )
            .group_by(WeaknessSignal.topic)
            .having(func.count(func.distinct(WeaknessSignal.question_id)) >= minimum_signals)
            .all()
        )
        # Sorted (not DB/insertion order) so this list — and anything
        # downstream that deterministically picks the "first" entry,
        # e.g. the Phase 2 preferred-topic selection below — is stable
        # across runs/databases, not just across repeated calls in the
        # same process.
        return sorted(row.topic for row in rows)

    def _collect_difficulty_signals(self, session, question, score, evaluation: Optional[EvaluationResult] = None) -> PerformanceSignals:
        """Builds the PerformanceSignals DifficultyPolicy reasons about,
        from data that actually exists today. See
        services/difficulty_policy.py for which fields are real vs.
        documented extension points — this method only ever populates
        real ones, several of which V1's policy doesn't act on yet but
        are collected now so a future policy version can start using
        them without InterviewEngine changing shape again.

        This is also the seam described in the Evaluation/Evidence
        Engine milestone: `evaluation.dimension_value(...)` returns a
        real value only when that dimension's AvailabilityStatus is
        AVAILABLE. LegacyEvaluationStrategy marks every one of these
        dimensions DEFERRED, so today this always yields None and
        DifficultyPolicy's behavior is unchanged — but the day a future
        evaluator marks e.g. conceptual_understanding AVAILABLE, that
        value flows into PerformanceSignals automatically, with no
        change needed here or in DifficultyPolicy's V1 decision logic
        (a V2 policy would still need to be written to actually use it).
        """
        previous_difficulty = None
        if question.difficulty in {d.value for d in DifficultyLevel}:
            previous_difficulty = DifficultyLevel(question.difficulty)

        # Recent primary-question scores in this session (most recent
        # first). Real data; not used by V1's decision math.
        recent_rows = (
            self.db.query(InterviewQuestion)
            .filter(
                InterviewQuestion.session_id == session.id,
                InterviewQuestion.score.isnot(None),
                InterviewQuestion.is_followup.is_(False),
            )
            .order_by(InterviewQuestion.id.desc())
            .limit(5)
            .all()
        )
        recent_scores = [r.score for r in recent_rows]

        topic = extract_topic(question.question_text)

        # Partial signal — see PerformanceSignals.historical_topic_weak_count
        # docstring for why this undercounts real topic exposure.
        historical_topic_weak_count = (
            self.db.query(UserWeakArea)
            .filter(
                UserWeakArea.user_id == session.user_id,
                UserWeakArea.topic == topic,
            )
            .count()
        )

        # If the question just answered IS a follow-up, that follow-up's
        # own outcome is real, available context for this decision.
        followup_asked = bool(question.is_followup)
        followup_score = score if followup_asked else None

        signals = PerformanceSignals(
            latest_score=score,
            previous_difficulty=previous_difficulty,
            recent_scores=recent_scores,
            topic=topic,
            historical_topic_weak_count=historical_topic_weak_count,
            followup_asked=followup_asked,
            followup_score=followup_score,
        )

        if evaluation is not None:
            signals.conceptual_understanding = evaluation.dimension_value(DimensionName.CONCEPTUAL_UNDERSTANDING)
            signals.technical_depth = evaluation.dimension_value(DimensionName.TECHNICAL_DEPTH)
            signals.completeness = evaluation.dimension_value(DimensionName.COMPLETENESS)
            signals.communication = evaluation.dimension_value(DimensionName.COMMUNICATION)
            signals.consistency = evaluation.dimension_value(DimensionName.CONSISTENCY)

        return signals

    def _persist_evaluation(
        self,
        session: InterviewSession,
        question: InterviewQuestion,
        evaluation: EvaluationResult,
    ) -> AnswerEvaluation:
        """Persists the structured evaluation and its evidence items.
        Called only when a real evaluation was performed (never for
        RETRY/gibberish/meaningless paths, which don't call evaluate()
        at all). This is additive record-keeping, not a state
        transition — it does not affect what InterviewEngine decides
        next, only what's available afterward for debugging/analytics/
        future personalization."""

        eval_row = AnswerEvaluation(
            user_id=session.user_id,
            session_id=session.id,
            question_id=question.id,
            strategy_name=evaluation.strategy_name,
            overall_score=evaluation.overall_score,
            confidence=evaluation.confidence,
        )
        self.db.add(eval_row)
        self.db.commit()
        self.db.refresh(eval_row)

        for item in evaluation.evidence:
            self.db.add(EvaluationEvidenceItem(
                evaluation_id=eval_row.id,
                user_id=session.user_id,
                session_id=session.id,
                question_id=question.id,
                evidence_type=item.evidence_type.value,
                source=item.source,
                content=item.description,
                value=item.value,
                confidence=item.confidence,
            ))
        self.db.commit()

        return eval_row

    def _record_weakness_signals(
        self,
        session: InterviewSession,
        question: InterviewQuestion,
        evaluation: EvaluationResult,
        eval_row: AnswerEvaluation,
    ) -> None:
        """Classifies the evaluation's AVAILABLE dimensions and persists
        each resulting decision as its own WeaknessSignal row.

        This method is purely additive record-keeping — like
        _persist_evaluation, it never reads back its own output to
        influence anything, never touches session.status/current_question/
        asked_questions, and its return value (None) cannot affect the
        caller's control flow even if someone tried. Question selection,
        difficulty, and completion are decided entirely elsewhere in this
        class, before and independently of this call.
        """
        topic = resolve_conservative_topic(question.question_text)

        decisions = self._weakness_classifier.classify(
            evaluation,
            topic,
            question_id=question.id,
            evaluation_id=eval_row.id,
            session_id=session.id,
            user_id=session.user_id,
        )

        for decision in decisions:
            self.db.add(WeaknessSignal(
                user_id=decision.user_id,
                session_id=decision.session_id,
                question_id=decision.question_id,
                evaluation_id=decision.evaluation_id,
                topic=decision.topic,
                source=decision.source.value,
                classification=decision.classification.value,
                evidence_value=decision.evidence_value,
                evidence_description=decision.evidence_description,
                confidence=decision.confidence,
                confidence_basis=decision.confidence_basis,
                reason=decision.reason,
                persistence_scope=decision.persistence_scope,
            ))

        if decisions:
            self.db.commit()

    def _record_event(
        self,
        session: InterviewSession,
        question: Optional[InterviewQuestion],
        transition_type: TransitionType,
        reason: str,
        new_stage: Optional[str] = None,
        score: Optional[int] = None,
    ) -> None:
        previous_stage = session.current_stage

        if new_stage and new_stage != previous_stage:
            session.current_stage = new_stage

        event = InterviewTransitionEvent(
            session_id=session.id,
            question_id=question.id if question else None,
            previous_stage=previous_stage,
            new_stage=session.current_stage,
            transition_type=transition_type.value,
            reason=reason,
            score=score,
        )
        self.db.add(event)
        self.db.commit()
