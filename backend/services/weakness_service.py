from db.models import UserWeakArea

def save_weak_area(db, user_id: int, topic: str, score: int):
    weak = UserWeakArea(
        user_id=user_id,
        topic=topic,
        score=score
    )

    db.add(weak)
    db.commit()

def extract_topic(question_text: str):
    question_text = question_text.lower()

    if "python" in question_text:
        return "Python"
    if "sql" in question_text:
        return "SQL"
    if "machine learning" in question_text:
        return "Machine Learning"

    return "General"

def get_user_weak_areas(db, user_id: int):
    return db.query(UserWeakArea)\
        .filter(UserWeakArea.user_id == user_id)\
        .order_by(UserWeakArea.created_at.desc())\
        .all()

def get_top_weak_topic(weak_areas):
    if not weak_areas:
        return None

    # latest ya sabse weak
    topic_count = {}

    for w in weak_areas:
        topic_count[w.topic] = topic_count.get(w.topic, 0) + 1

    # most frequent topic
    top_topic = max(topic_count, key=topic_count.get)

    return top_topic

def get_weak_topics_list(weak_areas):
    return list(set([w.topic for w in weak_areas]))