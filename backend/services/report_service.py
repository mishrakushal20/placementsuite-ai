from db.models import InterviewSession, InterviewQuestion


def generate_user_report(db, user_id: int):

    sessions = db.query(InterviewSession).filter(
        InterviewSession.user_id == user_id
    ).all()

    if not sessions:
        return None

    all_questions = []

    for session in sessions:
        all_questions.extend(session.questions)

    if not all_questions:
        return None

    total_score = 0
    total_questions = len(all_questions)

    topic_scores = {}

    for q in all_questions:
        if q.score is None:
            continue

        total_score += q.score

        topic = q.question_text.lower()

        if "python" in topic:
            key = "Python"
        elif "sql" in topic:
            key = "SQL"
        elif "machine learning" in topic:
            key = "Machine Learning"
        else:
            key = "General"

        if key not in topic_scores:
            topic_scores[key] = []

        topic_scores[key].append(q.score)

    avg_score = total_score / total_questions if total_questions > 0 else 0

    strengths = []
    weaknesses = []

    for topic, scores in topic_scores.items():
        avg = sum(scores) / len(scores)

        if avg >= 7:
            strengths.append(topic)
        elif avg <= 4:
            weaknesses.append(topic)

    recommendation = []

    for topic in weaknesses:
        recommendation.append(f"Focus more on {topic} and practice regularly")

    return {
        "total_questions": total_questions,
        "average_score": round(avg_score, 2),
        "strengths": strengths,
        "weaknesses": weaknesses,
        "recommendation": recommendation
    }