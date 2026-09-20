import random


def generate_followup(
    answer: str,
    score: int,
    context: str = ""
):

    answer_lower = answer.lower()

    # 🔥 GOOD ANSWER = NO FOLLOWUP
    if score >= 5:
        return None

    # 🔥 TOPIC-SPECIFIC FOLLOWUPS
    topic_followups = {

        "python": [
            "Can you explain Python decorators?",
            "What are Python lists and tuples?",
            "Why is Python popular in AI?"
        ],

        "sql": [
            "What is the difference between JOIN and UNION?",
            "Can you explain database normalization?",
            "What are indexes in SQL?"
        ],

        "api": [
            "What is the difference between REST and SOAP?",
            "How does API authentication work?",
            "What are HTTP methods?"
        ],

        "network": [
            "What is the difference between TCP and UDP?",
            "What is an IP address?",
            "How does DNS work?"
        ],

        "database": [
            "What is database indexing?",
            "What are ACID properties?",
            "Explain normalization."
        ],

        "oop": [
            "What is inheritance?",
            "Explain polymorphism.",
            "What is encapsulation?"
        ]
    }

    # 🔥 DETECT TOPIC
    detected_topic = None

    for topic in topic_followups.keys():

        if topic in answer_lower:
            detected_topic = topic
            break

    # 🔥 CONTEXTUAL FOLLOWUP
    if detected_topic:

        possible_questions = topic_followups[
            detected_topic
        ]

        # 🔥 avoid repeated followups
        unused_questions = [
            q for q in possible_questions
            if q.lower() not in context.lower()
        ]

        if unused_questions:
            return random.choice(unused_questions)

        return random.choice(possible_questions)

    # 🔥 DEPTH-BASED FOLLOWUPS

    if len(answer.split()) < 10:
        return (
            "Can you explain this in more detail "
            "with an example?"
        )

    # 🔥 GENERAL SMART FOLLOWUPS
    general_followups = [

        "Can you explain the internal working?",

        "What are the advantages and limitations?",

        "Can you explain a real-world use case?",

        "How would you optimize this system?",

        "What challenges can occur in this approach?"
    ]

    # 🔥 avoid repetition
    unused_general = [
        q for q in general_followups
        if q.lower() not in context.lower()
    ]

    if unused_general:
        return random.choice(unused_general)

    return random.choice(general_followups)