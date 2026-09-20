def get_next_difficulty(score: int):
    if score >= 8:
        return "hard"
    elif score >= 5:
        return "medium"
    else:
        return "easy"