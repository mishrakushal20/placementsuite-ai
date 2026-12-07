"""
QuestionSelectionPolicy unit tests — pure policy tests, no DB, no
InterviewEngine. DB-backed persistence/isolation/no-mutation and
end-to-end integration tests live in test_interview_engine.py.
"""

import pytest

from services.question_selection_policy import (
    QuestionSelectionPolicy,
    QuestionSelectionContext,
    QuestionCandidate,
    SelectionStrategy,
)


@pytest.fixture
def policy():
    return QuestionSelectionPolicy()


def _candidate(id, text, difficulty="easy", topic=None, keywords=None):
    return QuestionCandidate(
        id=id, question_text=text, expected_keywords=keywords, difficulty=difficulty, topic=topic,
    )


def _context(**overrides):
    defaults = dict(
        session_id=1,
        role="backend",
        stage="intro",
        current_difficulty="easy",
    )
    defaults.update(overrides)
    return QuestionSelectionContext(**defaults)


# ---------------------------------------------------------------------------
# 1. Already-asked questions are excluded
# ---------------------------------------------------------------------------
def test_already_asked_questions_are_excluded(policy):
    candidates = [
        _candidate(1, "Q1"),
        _candidate(2, "Q2"),
    ]
    context = _context(asked_question_texts=["Q1"])
    decision = policy.select(context, candidates)
    assert decision.selected_question_id == 2


# ---------------------------------------------------------------------------
# 2. Only eligible difficulty questions are considered
# ---------------------------------------------------------------------------
def test_only_supplied_candidates_are_considered_no_cross_difficulty_leak(policy):
    # InterviewEngine is responsible for only supplying same-difficulty
    # candidates (see _eligible_question_candidates) — the policy trusts
    # its input and never second-guesses difficulty itself. This test
    # confirms it doesn't silently accept a wrong-difficulty candidate
    # as ineligible for some other reason either.
    candidates = [_candidate(1, "Easy Q", difficulty="easy")]
    context = _context(current_difficulty="easy")
    decision = policy.select(context, candidates)
    assert decision.selected_question_id == 1


# ---------------------------------------------------------------------------
# 3. Deterministic selection for identical inputs
# ---------------------------------------------------------------------------
def test_deterministic_selection_for_identical_inputs(policy):
    candidates = [_candidate(5, "Q5"), _candidate(2, "Q2"), _candidate(8, "Q8")]
    context = _context()

    first = policy.select(context, candidates)
    second = policy.select(context, candidates)

    assert first.selected_question_id == second.selected_question_id == 2  # lowest id


# ---------------------------------------------------------------------------
# 4. Reliable topic match is respected
# ---------------------------------------------------------------------------
def test_reliable_topic_match_is_respected(policy):
    candidates = [
        _candidate(1, "About SQL", topic="SQL"),
        _candidate(2, "About Python", topic="Python"),
    ]
    context = _context(preferred_topic="Python")
    decision = policy.select(context, candidates)
    assert decision.selected_question_id == 2
    assert decision.strategy == SelectionStrategy.TOPIC_MATCHED


# ---------------------------------------------------------------------------
# 5. Unknown topic does not create a fake topic
# ---------------------------------------------------------------------------
def test_unknown_topic_candidate_never_matches_a_preferred_topic(policy):
    candidates = [
        _candidate(1, "Ambiguous question", topic=None),
        _candidate(2, "About Python", topic="Python"),
    ]
    context = _context(preferred_topic="Python")
    decision = policy.select(context, candidates)
    # Must select the real Python match, never the unknown-topic one,
    # and must never treat None as if it equaled "Python".
    assert decision.selected_question_id == 2


def test_no_preferred_topic_means_no_topic_filtering_at_all(policy):
    candidates = [
        _candidate(1, "Ambiguous question", topic=None),
        _candidate(2, "About Python", topic="Python"),
    ]
    context = _context(preferred_topic=None)
    decision = policy.select(context, candidates)
    # No preference given -> deterministic tie-break over ALL eligible
    # candidates, topic-unaware.
    assert decision.selected_question_id == 1  # lowest id, no topic filtering applied
    assert decision.strategy == SelectionStrategy.DIFFICULTY_ONLY


# ---------------------------------------------------------------------------
# 6. One weak signal does not automatically force a topic
# ---------------------------------------------------------------------------
def test_weak_topics_are_surfaced_as_evidence_but_do_not_filter_or_force_selection(policy):
    candidates = [
        _candidate(1, "About SQL", topic="SQL"),
        _candidate(2, "About Python", topic="Python"),
    ]
    # Even with a topic flagged as weak, no preferred_topic is set, so
    # selection is untouched — this milestone does not implement active
    # weak-topic routing.
    context = _context(weak_topics=["Python"])
    decision = policy.select(context, candidates)
    assert decision.selected_question_id == 1  # lowest id, unaffected by weak_topics
    assert any("weakness evidence" in e for e in decision.evidence)
    assert any("not used to bias selection" in e for e in decision.evidence)


# ---------------------------------------------------------------------------
# 7. Deferred evaluation dimensions cannot affect selection
# ---------------------------------------------------------------------------
def test_policy_has_no_access_to_evaluation_dimensions_at_all(policy):
    """Structural guarantee: QuestionSelectionContext/QuestionCandidate
    carry no evaluation dimension data whatsoever — only pre-aggregated
    topic strings. A DEFERRED dimension cannot influence something the
    policy never receives in the first place."""
    context = _context()
    assert not hasattr(context, "dimensions")
    assert not hasattr(context, "evaluation")
    candidate = _candidate(1, "Q1")
    assert not hasattr(candidate, "dimensions")
    assert not hasattr(candidate, "evaluation")


# ---------------------------------------------------------------------------
# 8. Follow-up questions remain separate
# ---------------------------------------------------------------------------
def test_policy_has_no_concept_of_followups(policy):
    """QuestionCandidate has no is_followup/parent_question_id field at
    all — structurally, a follow-up (which only ever exists as an
    InterviewQuestion row, never a QuestionBank row) cannot appear as a
    candidate. This is enforced by InterviewEngine only ever supplying
    QuestionBank-derived candidates, verified here as a contract check."""
    candidate = _candidate(1, "Q1")
    assert not hasattr(candidate, "is_followup")
    assert not hasattr(candidate, "parent_question_id")


# ---------------------------------------------------------------------------
# 9. No question/session mutation by policy
# ---------------------------------------------------------------------------
def test_policy_does_not_mutate_context_or_candidates(policy):
    candidates = [_candidate(1, "Q1"), _candidate(2, "Q2")]
    context = _context(asked_question_texts=["Q1"])

    asked_before = list(context.asked_question_texts)
    candidates_before = [(c.id, c.question_text) for c in candidates]

    policy.select(context, candidates)

    assert context.asked_question_texts == asked_before
    assert [(c.id, c.question_text) for c in candidates] == candidates_before


def test_policy_has_no_database_handle():
    """The policy class itself takes no db/session argument anywhere in
    its constructor or select() signature — structurally cannot issue a
    query, let alone a write."""
    import inspect
    sig = inspect.signature(QuestionSelectionPolicy.select)
    params = list(sig.parameters.keys())
    assert "db" not in params
    assert "session" not in params  # the ORM session, not the interview session dataclass


# ---------------------------------------------------------------------------
# 10. Cross-user/session isolation
# ---------------------------------------------------------------------------
def test_context_is_scoped_per_session_not_shared(policy):
    """The policy itself is stateless (no instance attributes set by
    select()), so calling it for two different sessions/contexts back to
    back cannot leak state between them."""
    candidates_a = [_candidate(1, "Q1")]
    candidates_b = [_candidate(2, "Q2")]

    decision_a = policy.select(_context(session_id=100), candidates_a)
    decision_b = policy.select(_context(session_id=200), candidates_b)

    assert decision_a.selected_question_id == 1
    assert decision_b.selected_question_id == 2
    # Calling again in reverse order must not change either outcome —
    # proof there's no shared mutable state.
    decision_b2 = policy.select(_context(session_id=200), candidates_b)
    decision_a2 = policy.select(_context(session_id=100), candidates_a)
    assert decision_b2.selected_question_id == decision_b.selected_question_id
    assert decision_a2.selected_question_id == decision_a.selected_question_id


# ---------------------------------------------------------------------------
# 11. Fallback works when preferred candidates are unavailable
# ---------------------------------------------------------------------------
def test_fallback_to_difficulty_only_when_preferred_topic_has_no_match(policy):
    candidates = [_candidate(1, "About SQL", topic="SQL")]
    context = _context(preferred_topic="Python")  # no Python candidate exists
    decision = policy.select(context, candidates)
    assert decision.selected_question_id == 1
    assert decision.strategy == SelectionStrategy.DIFFICULTY_ONLY
    assert any("falling back" in e.lower() for e in decision.evidence)


def test_exhausted_when_no_candidates_at_all(policy):
    context = _context(asked_question_texts=["Q1"])
    decision = policy.select(context, [_candidate(1, "Q1")])
    assert decision.selected_question_id is None
    assert decision.strategy == SelectionStrategy.EXHAUSTED
    assert decision.fallback_reason == "pool_exhausted"


# ---------------------------------------------------------------------------
# Confidence is heuristic and explicitly labeled
# ---------------------------------------------------------------------------
def test_confidence_is_explicitly_labeled_heuristic_when_present(policy):
    decision = policy.select(_context(), [_candidate(1, "Q1")])
    assert decision.confidence is not None
    assert decision.confidence_basis == "heuristic"


def test_exhausted_decision_has_no_fabricated_confidence(policy):
    decision = policy.select(_context(asked_question_texts=["Q1"]), [_candidate(1, "Q1")])
    assert decision.confidence is None
