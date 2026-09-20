from db.models import Resume
import re

def get_latest_resume(db, user_id: int):
    return db.query(Resume)\
        .filter(Resume.user_id == user_id)\
        .order_by(Resume.created_at.desc())\
        .first()

def extract_keywords(text: str):
    words = re.findall(r'\b[a-zA-Z]{3,}\b', text.lower())

    # remove common words
    stopwords = {"the", "and", "for", "with", "you", "your", "are"}

    keywords = [w for w in words if w not in stopwords]

    return list(set(keywords))[:20]  # top 20 keywords

def generate_resume_questions(resume_text: str):
    questions = []

    if "python" in resume_text.lower():
        questions.append("Explain OOP concepts in Python")

    if "sql" in resume_text.lower():
        questions.append("What is normalization in DBMS?")

    if "project" in resume_text.lower():
        questions.append("Explain one of your projects in detail")

    if "machine learning" in resume_text.lower():
        questions.append("What ML algorithm have you used and why?")

    if not questions:
        questions.append("Tell me about yourself")

    return questions