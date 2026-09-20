import re


# 🔥 detect random gibberish
def is_gibberish(text: str):

    text = text.lower().strip()

    # too short
    if len(text) < 3:
        return True

    # repeated same char
    if len(set(text)) <= 2:
        return True

    # random keyboard spam
    pattern = r'^[a-zA-Z]{1,}$'

    if re.match(pattern, text):

        vowels = "aeiou"

        vowel_count = sum(1 for c in text if c in vowels)

        # almost no vowels = suspicious
        if vowel_count <= 1 and len(text) > 5:
            return True

    return False


# 🔥 detect meaningless short answers
def is_meaningless_answer(text: str):

    bad_answers = [
        "yes",
        "no",
        "ok",
        "okay",
        "hmm",
        "lol",
        "idk",
        "sorry"
    ]

    text = text.lower().strip()

    if text in bad_answers:
        return True

    # too few words
    words = text.split()

    if len(words) < 3:
        return True

    return False