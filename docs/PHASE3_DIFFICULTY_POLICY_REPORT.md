# DifficultyPolicy — Milestone Report

Committed on top of the accepted InterviewEngine milestone (`cd0b482`), itself on top of Phase 0/1 (`00b41ed`) and the untouched baseline. Nothing in prior milestones was modified except `InterviewEngine._select_next_question` and the removal of `_next_difficulty` — both expected, scoped changes per your instructions.

---

## 1. Files changed

| File | Type |
|---|---|
| `backend/services/difficulty_policy.py` | **New** — the policy module |
| `backend/tests/test_difficulty_policy.py` | **New** — 18 unit tests |
| `docs/DIFFICULTY_POLICY.md` | **New** — dedicated design/reference doc |
| `docs/PHASE3_DIFFICULTY_POLICY_REPORT.md` | **New** — this report |
| `backend/services/interview_engine.py` | Modified — `_next_difficulty` removed, replaced by `_collect_difficulty_signals` + a `DifficultyPolicy` call in `_select_next_question` |
| `docs/ARCHITECTURE.md` | Updated — DifficultyPolicy added to the service table and answer-flow diagram |
| `docs/PHASE2_INTERVIEW_ENGINE_REPORT.md` | Updated — forward-pointing note that its recommended next milestone is done |

One incidental correction while doing this: the docs from the previous two milestones (`CURRENT_STATE_AUDIT.md`, `PHASE0_PHASE1_REPORT.md`, `ARCHITECTURE.md`, `PHASE2_INTERVIEW_ENGINE_REPORT.md`) had only ever been written into the delivery zip, never actually committed into the working repository I'm diffing against. I've fixed that — all docs now live under a single root-level `docs/` and are committed like everything else. No content changed as part of that fix, just where it's tracked.

---

## 2. DifficultyPolicy architecture

`DifficultyPolicy` is a stateless class with one public method:

```python
class DifficultyPolicy:
    def decide(self, signals: PerformanceSignals) -> DifficultyDecision: ...
```

No DB session, no side effects, safe to call repeatedly with the same input (verified by a dedicated determinism test). It does not select questions, does not create follow-ups, does not mutate anything — it only decides. `InterviewEngine` owns everything that happens as a result of that decision, exactly as instructed.

---

## 3. Decision contract

```python
@dataclass
class DifficultyDecision:
    target_difficulty: DifficultyLevel   # easy | medium | hard | expert (reserved)
    previous_difficulty: Optional[DifficultyLevel]
    decision: DecisionType               # increase | decrease | hold
    reason: str
    evidence: List[str]
    confidence: float
    policy_version: str                  # "v1-legacy-threshold-fallback"
```

Plain Python `dataclasses` rather than Pydantic — this module has no request/response boundary to validate against (it's called in-process by `InterviewEngine`, never deserialized from JSON), so a dataclass gives the same structure and equality semantics without adding a dependency this module doesn't need. Happy to switch to Pydantic if you'd rather standardize on it regardless.

---

## 4. Current signals actually used

Only two, and only one drives the actual decision:

- **`latest_score`** (the blended 0-10 score from `EvaluationService`) — the sole input to the V1 threshold rule.
- **`previous_difficulty`** — used only to compute `decision` (increase/decrease/hold) and to clamp at the min/max boundary. It does not change *what* difficulty is recommended, only how that recommendation is labeled relative to where the candidate was.

---

## 5. Signals deferred

Collected today but **not used** in V1's decision (present in `evidence`, explicitly labeled "not yet used"):
- `recent_scores` (last 5 primary-question scores this session — real, derivable from `InterviewQuestion` rows)
- `topic` (via `extract_topic()` — real, if simplistic keyword matching)
- `historical_topic_weak_count` (count of past `UserWeakArea` rows for this topic — real but partial, see limitation below)
- `followup_asked` / `followup_score` (real when a follow-up occurred)

**Not available at all yet** (fields exist on `PerformanceSignals`, always `None`, documented as extension points for the future Evaluation/Evidence Engine milestone): `conceptual_understanding`, `technical_depth`, `completeness`, `communication`, `consistency`, `topic_mastery_estimate`. `EvaluationService.evaluate_answer()` returns one blended score and a feedback string today — there is nothing honest to put in these fields until that changes.

Full detail, including why `historical_topic_weak_count` specifically undercounts (it only logs past *weak* answers, never strong ones on the same topic), is in `docs/DIFFICULTY_POLICY.md`.

---

## 6. V1 policy logic

Exactly the old rule, isolated and labeled as a fallback:

```
score >= 8 -> hard
score >= 5 -> medium
otherwise  -> easy
```

Clamped to `[EASY, HARD]`. `decision` compares the result against `previous_difficulty`. Missing `latest_score` holds at `previous_difficulty` (or defaults to MEDIUM) with confidence 0.2, rather than guessing a direction. `confidence` for a real score is deterministic — distance to the nearest threshold boundary, 0.4 at a boundary up to 0.9 at the extremes — a reasonable heuristic for one scalar signal, explicitly documented as not a calibrated probability.

**Decision stability:** no hysteresis is implemented in V1 (per your explicit "don't over-engineer V1" instruction), but `recent_scores` already gives a future policy version the history it would need to smooth over a single noisy answer, without `InterviewEngine` or the decision contract changing shape. `decide()` is the one seam such a rule would touch.

---

## 7. InterviewEngine integration

`InterviewEngine._select_next_question` now does exactly the three steps you specified:

```python
signals = self._collect_difficulty_signals(session, question, score)   # 1. collect evidence
decision = self._difficulty_policy.decide(signals)                      # 2. call the policy
next_difficulty = decision.target_difficulty.value                      # 3. act on target_difficulty
# ... selects/creates the next question at next_difficulty ...
```

`_next_difficulty` (the old inline formula) no longer exists anywhere in `interview_engine.py`. `InterviewEngine` contains zero threshold numbers or score comparisons for difficulty.

**Transition audit (§9 of your instructions):** the decision's `reason`, `decision` type, and `confidence` are folded into the *same* `InterviewTransitionEvent` the `NEXT_QUESTION` transition already writes — no second, duplicate event. The event's `reason` field now reads, e.g.:

> `Legacy threshold policy (v1-legacy-threshold-fallback): score 7 maps to 'medium' (>= 8 -> hard, >= 5 -> medium, else easy). [decision=hold, confidence=0.6]`

which is queryable/greppable for future debugging and analytics without a schema change.

---

## 8. Tests added

`backend/tests/test_difficulty_policy.py` — 18 tests (pure unit tests, no DB, no `InterviewEngine`):

1. `test_strong_performance_recommends_hard`
2. `test_acceptable_performance_recommends_medium`
3. `test_weak_performance_recommends_easy`
4. `test_minimum_difficulty_boundary_holds_at_easy`
5. `test_maximum_difficulty_boundary_holds_at_hard`
6. `test_same_score_different_previous_difficulty_yields_different_decision_type`
7. `test_missing_score_holds_with_low_confidence`
8. `test_missing_score_and_missing_previous_defaults_to_medium`
9. `test_repeated_identical_input_yields_identical_output`
10. `test_confidence_lower_at_threshold_boundary_than_at_extreme`
11. `test_evidence_surfaces_collected_but_unused_signals_honestly`
12. `test_legacy_threshold_compatibility` (parametrized over 6 representative scores)
13. `test_policy_version_is_labeled_as_legacy_fallback`

That's more than your minimum 10 — items 7/8 split "invalid/missing signal handling" into two cases (missing score alone vs. missing score *and* missing previous difficulty) because they hit different code paths, and item 12 is parametrized rather than one test, covering the full legacy-compatibility range explicitly.

---

## 9. Total test results

```
tests/test_difficulty_policy.py  .................. (18 passed)
tests/test_interview_engine.py   ............        (12 passed)
tests/test_phase1_scenarios.py   ..........          (10 passed)
================================ 40 passed in ~8.1s ================================
```

Run 3 times consecutively with no flakiness. App boot (route registration, config loading) reverified after the integration change.

---

## 10. Remaining limitations

All documented in full in `docs/DIFFICULTY_POLICY.md`; summarized here:

- V1 reacts to a single scalar score with no smoothing — the oscillation-prevention requirement is satisfied *architecturally* (the seam exists via `recent_scores`) but not *behaviorally* yet, per your explicit instruction not to over-engineer V1.
- Topic, recent history, and follow-up outcome are collected but don't influence the decision yet.
- `confidence` is a heuristic, not a calibrated probability.
- `historical_topic_weak_count` is partial (weak instances only, not exposure/mastery).
- No EXPERT-tier support (no backing question data).
- `_select_fallback_question` (the "3 consecutive failures" path) still doesn't use `DifficultyPolicy` at all — it never used difficulty as a selection criterion even before this milestone (it just switches topic within the same role, ignoring difficulty), so there was nothing to migrate there. This is called out in case it looks like an oversight: it isn't, it's unchanged pre-existing behavior.

---

## 11. Recommended next milestone

Proposed, not started:

**Evaluation/Evidence Engine — but scoped narrowly, not the full LLM rewrite.** The single highest-leverage next step, given what DifficultyPolicy now exposes, is replacing `EvaluationService.evaluate_answer()`'s single blended score with a small set of real sub-signals (even a structured but still rule-based breakdown, not necessarily LLM-based yet) — specifically the ones `PerformanceSignals` already has fields waiting for: `conceptual_understanding`, `technical_depth`, `completeness`, `communication`. Doing this unlocks two things without any further `InterviewEngine` changes: (a) `DifficultyPolicy` V2 can start using more than one signal, and (b) the reporting/weakness system gets real dimensions instead of one number. This is deliberately smaller than "the Evaluation Engine" as described in the master documentation — it's the first, bounded slice of it, in the same spirit as how DifficultyPolicy was scoped relative to the full adaptive-intelligence vision.

Waiting for your approval before starting anything.

---

**Update: this milestone is done.** See `docs/EVALUATION_ENGINE.md` and `docs/PHASE4_EVALUATION_EVIDENCE_REPORT.md`. As anticipated here, `DifficultyPolicy` itself did not need to change — only `InterviewEngine`'s signal-collection step did.
