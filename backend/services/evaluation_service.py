from services.ai_service import get_similarity_score


def evaluate_answer(
    answer: str,
    expected_keywords: str,
    difficulty: str = "easy"
):

    answer_lower = answer.lower()

    # 🔥 SAFE KEYWORD HANDLING
    if not expected_keywords:
        expected_keywords = ""

    keywords = [
        k.strip().lower()
        for k in expected_keywords.split(",")
        if k.strip()
    ]

    # 🔥 QUESTION TOPIC DETECTION
    topic_keywords = {
        "sql": ["sql", "join", "query", "table", "database"],
        "python": ["python", "function", "class", "list", "tuple"],
        "api": ["api", "request", "response", "endpoint"],
        "network": ["network", "protocol", "ip", "tcp"],
        "database": ["database", "index", "query", "sql"]
    }

    detected_topic = None

    for topic, words in topic_keywords.items():

        if any(
            word in expected_keywords.lower()
            for word in words
        ):
            detected_topic = topic
            break

    matched_keywords = []
    partial_matches = []
    missing_keywords = []

    # 🔥 KEYWORD MATCHING
    for keyword in keywords:

        if keyword in answer_lower:
            matched_keywords.append(keyword)

        elif any(
            word in answer_lower
            for word in keyword.split()
        ):
            partial_matches.append(keyword)

        else:
            missing_keywords.append(keyword)

    # 🎯 KEYWORD SCORE
    keyword_score = 0

    keyword_score += len(matched_keywords) * 2
    keyword_score += len(partial_matches) * 1

    if len(keywords) > 0:
        keyword_score = (
            keyword_score / (len(keywords) * 2)
        ) * 10

    else:
        keyword_score = 0

    # 🧠 ANSWER LENGTH
    word_count = len(answer.split())

    # 🔥 SENTENCE QUALITY CHECK
    sentences = answer.split(".")

    meaningful_sentences = 0

    for sentence in sentences:

        words = sentence.strip().split()

        if len(words) >= 5:
            meaningful_sentences += 1

    # 🚨 LOW QUALITY TECHNICAL ANSWER
    technical_words = [
        "system", "database", "function",
        "algorithm", "process", "query",
        "class", "object", "network",
        "api", "server", "client"
    ]

    technical_match = any(
        word in answer_lower
        for word in technical_words
    )

    # 🚨 TECHNICAL WORD SPAM DETECTION
    if word_count > 10 and meaningful_sentences == 0:
        keyword_score -= 3

    if word_count > 15 and not technical_match:
        keyword_score -= 2

    if word_count < 5:
        keyword_score -= 2

    elif word_count > 20:
        keyword_score += 1

    # 🚀 DIFFICULTY MULTIPLIER
    multiplier = {
        "easy": 1,
        "medium": 1.5,
        "hard": 2
    }

    keyword_score *= multiplier.get(
        difficulty,
        1
    )

    # 🔥 AI SEMANTIC SCORE
    similarity = get_similarity_score(
        answer,
        expected_keywords
    )

    ai_score = similarity * 10

    print("AI Similarity:", similarity)

    # 🚨 TOPIC MISMATCH DETECTION
    if similarity > 0.5 and len(matched_keywords) == 0:
        ai_score *= 0.4

    # 🔥 ANSWER TOPIC VALIDATION
    if detected_topic:

        topic_match = any(
            word in answer_lower
            for word in topic_keywords[detected_topic]
        )

        if not topic_match:
            ai_score *= 0.3
            keyword_score *= 0.5

    # 🔥 PREVENT NEGATIVE SCORE
    keyword_score = max(keyword_score, 0)

    # 🔥 FINAL HYBRID SCORE
    final_score = (
        keyword_score * 0.5
    ) + (
        ai_score * 0.5
    )

    final_score = int(
        min(final_score, 10)
    )

    final_score = max(final_score, 0)

    # 🎯 SMART FEEDBACK
    feedback = ""

    if similarity > 0.75:
        feedback += (
            "Excellent answer. "
            "You have a strong conceptual understanding. "
        )

    elif similarity > 0.5:
        feedback += (
            "Good answer, but you can improve clarity and depth. "
        )

    else:
        feedback += (
            "Weak answer. "
            "You are missing key concepts. "
        )

    if matched_keywords:
        feedback += (
            f"You covered important concepts like: "
            f"{', '.join(matched_keywords)}. "
        )

    if partial_matches:
        feedback += (
            f"You partially covered: "
            f"{', '.join(partial_matches)}. "
        )

    if missing_keywords:
        feedback += (
            f"You missed key concepts such as: "
            f"{', '.join(missing_keywords)}. "
        )

    if similarity < 0.7:
        feedback += (
            "Try to include proper definitions, "
            "working principles, and real-world examples. "
        )

    if meaningful_sentences == 0:
        feedback += (
            "Your answer lacks proper explanation structure. "
        )

    if word_count < 5:
        feedback += (
            "Your answer is too short. "
            "Try to explain in more detail. "
        )

    elif word_count > 25:
        feedback += (
            "Good detailed answer. "
            "Try to keep it structured and to the point. "
        )

    return final_score, feedback