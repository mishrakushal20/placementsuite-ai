"""
The single authoritative source for the controlled topic taxonomy used
by QuestionBank.topic and question-selection topic matching.

Before this module existed, the same three labels were independently
hardcoded as string literals in three different files
(weakness_classifier.py, weakness_service.py, report_service.py) that
happened to agree with each other by convention, not by sharing a
source. This module is that shared source for the two call sites this
milestone actually touches:

  - services/weakness_classifier.py's resolve_conservative_topic()
  - services/question_bank_authoring.py (this milestone's new
    authoring/validation contract)

services/weakness_service.py's legacy extract_topic() (which also
emits a fabricated "General" default — a different, pre-existing
behavior this milestone does not touch) and services/report_service.py's
own inline classifier are deliberately NOT repointed at this module.
Both are documented, pre-existing, unreconciled legacy code outside
this milestone's scope (see docs/QUESTION_ENGINE_PHASE4_AUDIT.md,
"Topic representation") — the brief is explicit that neither should be
modified absent a proven compatibility break, and this audit found
none.

Adding a new topic means adding it here, once — not in three places.
"""

from typing import FrozenSet

# The intentionally small, explicit set of topics the system currently
# supports. Do not expand this casually — see
# docs/QUESTION_ENGINE_PHASE4_AUDIT.md and
# docs/QUESTION_ENGINE.md ("Topic taxonomy") for why it stays small.
TOPIC_PYTHON = "Python"
TOPIC_SQL = "SQL"
TOPIC_MACHINE_LEARNING = "Machine Learning"

SUPPORTED_TOPICS: FrozenSet[str] = frozenset({
    TOPIC_PYTHON,
    TOPIC_SQL,
    TOPIC_MACHINE_LEARNING,
})


def is_supported_topic(topic: str) -> bool:
    """True only for an exact match against a supported label. Never
    True for None -- callers that want to treat None/unknown as valid
    (it usually is) must check for that separately; this function
    answers one question only: "is this specific, non-null string a
    taxonomy member?" Never fuzzy, never case-insensitive -- "python"
    or "PYTHON" are not "Python" as far as this function is concerned,
    by design: the taxonomy is a small set of exact labels, not a
    keyword family."""
    return topic in SUPPORTED_TOPICS
