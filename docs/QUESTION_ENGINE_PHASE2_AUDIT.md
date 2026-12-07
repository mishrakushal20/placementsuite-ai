# Question Engine — Phase 2 Audit (pre-implementation)

Inspected before making any behavioral change, per the milestone brief. Covers exactly the items it asked for.

## `QuestionSelectionContext` (unchanged by this audit — `backend/services/question_selection_policy.py`)

Already has `preferred_topic: Optional[str] = None` and `weak_topics: List[str] = field(default_factory=list)`. `preferred_topic` is the only field that filters; `weak_topics` is currently evidence-only. Nothing on this dataclass needs to change shape for Phase 2 — Phase 2 only needs `InterviewEngine` to start *populating* `preferred_topic` from `weak_topics` under a flag, which the contract already supports.

## `QuestionSelectionDecision`

Already carries `strategy` (`TOPIC_MATCHED` / `DIFFICULTY_ONLY` / `EXHAUSTED`), `reason`, `evidence: List[str]`, `fallback_reason`. This already distinguishes "topic preference was honored" from "fell back" from "exhausted" at the policy level — Phase 2 does not need new fields here. The only gap is that nothing upstream currently sets `preferred_topic`, so `TOPIC_MATCHED` is reachable today only via direct/test calls, never through `InterviewEngine`.

## `SelectionPolicy` (`QuestionSelectionPolicy.select`)

Confirmed unchanged from Phase 1 and sufficient as-is:
- Step 1 excludes already-asked candidates (by text) before anything else — so a preferred-topic match can never resurrect an already-asked question.
- Step 2: if `preferred_topic` is set, filters to candidates whose `topic == preferred_topic` (exact string match, `None` never matches `None`-as-a-request because `if context.preferred_topic:` guards the empty/`None` case). If matches exist, deterministic lowest-id pick among them → `TOPIC_MATCHED`. If none exist, explicitly falls through to difficulty-only selection, with the fallback recorded in `evidence`.
- Step 3: deterministic lowest-id pick over all remaining eligible candidates → `DIFFICULTY_ONLY`.
- No candidates at all after already-asked exclusion → `EXHAUSTED`, no confidence fabricated.

This already satisfies the brief's "preferred-topic semantics" section (exclude asked → attempt preferred-topic → fall back deterministically → never fail when a normal eligible question exists) **without any code change to the policy itself**. Phase 2's only real work is upstream: deciding *when* `InterviewEngine` is allowed to populate `preferred_topic`, and under what flag.

## `_sufficiently_weak_topics()`

Confirmed unchanged from Phase 1 and already satisfies every aggregation constraint the brief restates:
- `func.count(func.distinct(WeaknessSignal.question_id)) >= minimum_signals` (default `minimum_signals=2`) — already requires ≥2 **distinct answer/question instances**, not dimension rows.
- `WeaknessSignal.classification == "weakness"` — already excludes anything that isn't an actual weakness classification.
- `WeaknessSignal.topic.isnot(None)` — already excludes unknown-topic rows (a `WeaknessSignal` is only ever written with `topic=resolve_conservative_topic(question.question_text)`, which is `None` for unresolvable text — never a fabricated `"General"` bucket).
- DEFERRED dimensions are excluded further upstream, in `WeaknessClassifier.classify()` (`if dimension is None or dimension.status != AvailabilityStatus.AVAILABLE: continue` — confirmed in `services/weakness_classifier.py` line 158) — a `WeaknessSignal` row is structurally never created from a DEFERRED dimension in the first place, so `_sufficiently_weak_topics()` never even sees one.

No change needed to this method for Phase 2.

## Current `preferred_topic` handling

Confirmed: **nothing in `InterviewEngine` sets `preferred_topic` today.** `_select_next_question`'s default branch builds `QuestionSelectionContext` with `weak_topics=weak_topics` but never maps that onto `preferred_topic` (see current code, lines ~671-679). This is exactly the deliberate inertness documented in `docs/QUESTION_ENGINE.md`'s "What this milestone does NOT do" section from Phase 1 — Phase 2's job is to close this one gap, behind a flag.

## Current topic resolution

`resolve_conservative_topic(question_text)` (in `services/weakness_classifier.py`) recognizes exactly 3 keyword topics — `"python"` → `"Python"`, `"sql"` → `"SQL"`, `"machine learning"` → `"Machine Learning"` — and returns `None` for everything else. Critically: **this is the single function used on both sides of the match** — once to resolve the just-answered/weak question's topic when writing `WeaknessSignal.topic`, and once to resolve every `QuestionCandidate.topic` in `_eligible_question_candidates()`. Because both sides go through the identical classifier, a `preferred_topic == candidate.topic` match is not a coincidental string match between two different heuristics — it's the same heuristic agreeing with itself. This is as reliable as topic matching gets without a real `QuestionBank.topic` column, and per the brief's explicit instruction, **no new or expanded keyword classifier is introduced in this milestone.** The 3-topic ceiling is a real, documented limitation (see "Limitations" in the Phase 2 report) — most questions will resolve to `None` on both sides, which means `preferred_topic` will frequently find no matching candidates and safely fall back to `DIFFICULTY_ONLY`. This is the expected, honest behavior when topic metadata is unavailable, not a bug.

## `InterviewEngine` integration points

Exactly one call site needs a change: `_select_next_question`'s default (non-legacy-weak-topic-routing) branch, where `QuestionSelectionContext(... weak_topics=weak_topics)` is constructed (current lines ~671-679). This is the only place `_sufficiently_weak_topics()` is already called and a `QuestionSelectionContext` is already built with real weakness data in scope. `start()`'s default branch is **not** changed — there is no prior answer yet at `start()` time, so there is no fresh evidence to reconsider there beyond what the legacy `ENABLE_WEAK_TOPIC_ROUTING` path (already separate, already untouched) does.

## Existing tests reviewed

All 16 `test_question_selection_policy.py` tests and all 26 `test_interview_engine.py` tests (including the 6 Phase 1 integration tests) were re-read. None assume `preferred_topic` stays unset — `test_weak_topics_are_surfaced_as_evidence_but_do_not_filter_or_force_selection` specifically asserts today's *default* (`preferred_topic` absent) inert behavior, which must keep passing unchanged once the new flag defaults off. Confirmed no existing test needs modification; Phase 2 is purely additive.

## Conclusion / what Phase 2 actually has to build

Given the above, Phase 2 does not need to touch `question_selection_policy.py`, `weakness_classifier.py`, or `difficulty_policy.py` at all. The entire change is:

1. A new flag, `ENABLE_WEAKNESS_AWARE_SELECTION`, in `core/config.py`, following the exact existing `ENABLE_WEAK_TOPIC_ROUTING` pattern (default `"false"`).
2. In `_select_next_question`'s default branch only: when the flag is on, pick the first (deterministically — see Phase 2 report) topic from `weak_topics` and pass it as `context.preferred_topic`; when the flag is off, pass `None` exactly as today.
3. Make `selection_reason` explicitly state whether the preference was applied, had no match (fell back), or was never attempted (flag off / no sufficiently-weak topic) — reusing `QuestionSelectionDecision.strategy`/`evidence`, which already carries this distinction, and the existing `_record_event` reason string — no new event table or schema.
