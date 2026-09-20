import random
from db.models import QuestionBank


# 🔥 generate first question
def generate_question(
    db,
    role: str,
    difficulty: str = "easy",
    asked_questions=None,
    topic=None
):

    if asked_questions is None:
        asked_questions = []

    query = db.query(QuestionBank).filter(
        QuestionBank.role.ilike(f"%{role}%"),
        QuestionBank.difficulty == difficulty
    )

    # 🔥 topic filtering
    if topic:
        query = query.filter(
            QuestionBank.question_text.ilike(f"%{topic}%")
        )

    questions = query.all()

    # 🔥 avoid repeated questions
    filtered_questions = [
        q for q in questions
        if q.question_text not in asked_questions
    ]

    # 🔥 fallback if all questions already asked
    
    if not filtered_questions:
        return None

    selected_question = random.choice(filtered_questions)

    return {
        "question": selected_question.question_text,
        "keywords": selected_question.expected_keywords,
        "difficulty": selected_question.difficulty
    }


# 🔥 next question engine
def get_next_question(
    db,
    role: str,
    difficulty: str,
    asked_questions=None,
    topic=None
):

    if asked_questions is None:
        asked_questions = []

    query = db.query(QuestionBank).filter(
        QuestionBank.role.ilike(f"%{role}%"),
        QuestionBank.difficulty == difficulty
    )

    # 🔥 topic filtering
    if topic:
        query = query.filter(
            QuestionBank.question_text.ilike(f"%{topic}%")
        )

    questions = query.all()

    # 🔥 avoid repeated questions
    filtered_questions = [
        q for q in questions
        if q.question_text not in asked_questions
    ]

    # 🔥 fallback if all questions exhausted

    if not filtered_questions:
        return None

    selected = random.choice(filtered_questions)

    return {
        "question": selected.question_text,
        "keywords": selected.expected_keywords,
        "difficulty": selected.difficulty
    }