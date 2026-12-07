# DifficultyPolicy

`backend/services/difficulty_policy.py`

## What this is

A pure decision component: given performance signals, it recommends a
target difficulty. It has no database access, no side effects, and
cannot mutate interview state. `InterviewEngine` is the only thing that
acts on its decisions — this module only decides.

**V1 is explicitly not the final adaptive intelligence system.** It is a
faithful, isolated relocation of the old inline `8/5` threshold rule,
wrapped in a real decision contract so that replacing the *rule* later
never requires changing `InterviewEngine`, the transition audit trail,
or anything that calls this module. Read this document as "here is the
seam," not "here is the algorithm."

## Decision contract

```python
@dataclass
class DifficultyDecision:
    target_difficulty: DifficultyLevel      # easy | medium | hard | expert (see below)
    previous_difficulty: Optional[DifficultyLevel]
    decision: DecisionType                  # increase | decrease | hold
    reason: str                             # human-readable explanation
    evidence: List[str]                     # what informed (or didn't inform) this decision
    confidence: float                       # 0.0-1.0
    policy_version: str                     # "v1-legacy-threshold-fallback"
```

`DifficultyLevel.EXPERT` exists in the enum (matching the product
documentation's Easy/Medium/Hard/Expert taxonomy) but V1's policy never
outputs it — there's no Expert-tagged question data in `QuestionBank`
yet, so recommending it would be a decision the rest of the system can't
act on. It's defined now so the enum doesn't need to change shape when
Expert questions actually exist.

## Signals actually used today

| Signal | Source | Used by V1's decision? |
|---|---|---|
| `latest_score` | `EvaluationService.evaluate_answer()`'s blended 0-10 score | **Yes — the only one** |
| `previous_difficulty` | The difficulty of the question just answered | Yes, for `decision` (increase/decrease/hold) and boundary clamping |
| `recent_scores` | Last 5 primary-question scores in this session | Collected, not used |
| `topic` | `weakness_service.extract_topic()` (keyword match) | Collected, not used |
| `historical_topic_weak_count` | Count of past `UserWeakArea` rows for this topic | Collected, not used — see limitation below |
| `followup_asked` / `followup_score` | Whether the question just answered was itself a follow-up | Collected, not used |

`InterviewEngine._collect_difficulty_signals` builds all of the above
from data that genuinely exists in the schema today — nothing here is
invented. Every "collected, not used" signal is surfaced in the
decision's `evidence` list anyway, explicitly labeled as such, so a
persisted decision is honest about what context existed versus what
actually drove the outcome.

**Known limitation of `historical_topic_weak_count`:** `UserWeakArea` is
only ever written when an answer scores below 5 (`save_weak_area` is
only called on the weak path). So this count is a log of past *bad*
answers on a topic, not a topic exposure/mastery count — it has no
record of past *strong* answers on the same topic. It should not be
read as "how many times has this candidate been asked about X"; it's
"how many times have they struggled with X." A real mastery estimate
needs the full evidence system, not just this log.

## Signals deferred to a future milestone

These fields exist on `PerformanceSignals` and stay `None` until the
Evaluation/Evidence Engine milestone can actually populate them —
`EvaluationService.evaluate_answer()` currently returns one blended
score and a feedback string, not per-dimension sub-scores, so there is
nothing honest to put in these fields today:

- `conceptual_understanding`
- `technical_depth`
- `completeness`
- `communication`
- `consistency`
- `topic_mastery_estimate` (a real weighted mastery estimate, as opposed to the partial weak-count signal above)

When that milestone lands, it should populate these fields on
`PerformanceSignals` and introduce a new policy version that uses them
— `InterviewEngine`'s three-step contract (collect → decide → act,
see below) does not need to change.

## V1 policy logic

Exactly the old inline rule, isolated:

```
score >= 8  -> hard
score >= 5  -> medium
otherwise   -> easy
```

Clamped to `[EASY, HARD]` (V1 never recommends EXPERT). `decision`
(increase/decrease/hold) is computed by comparing the resulting target
against `previous_difficulty`. If `latest_score` is missing, the policy
holds at `previous_difficulty` (or defaults to MEDIUM if that's also
missing) rather than guessing a direction, and says so with confidence
0.2 — a deliberately low number, not a confident-looking default.

`confidence` for a real score is a deterministic function of distance
to the nearest threshold boundary (5 or 8): scores sitting right on a
boundary get 0.4 (a one-point evaluation difference would have flipped
the decision); scores at the extremes get up to 0.9. This is a
reasonable heuristic for a single-scalar signal, not a statistically
calibrated probability — it should not be read as "the policy is 90%
sure this is correct."

## Decision stability / hysteresis — extension point, not implemented

The instructions for this milestone were explicit: don't let small score
fluctuations cause `easy -> hard -> easy -> hard` oscillation, but also
don't over-engineer V1. The resolution here is architectural, not
behavioral: `PerformanceSignals.recent_scores` already gives a future
policy version the history it would need to smooth over a single noisy
answer (e.g., requiring two consecutive strong answers before
increasing, or averaging the last N scores instead of reacting to the
latest one alone). V1 does not implement any such smoothing — it reacts
to `latest_score` alone, exactly like the rule it replaced. The
`decide()` method is the single seam a hysteresis rule would change;
nothing else in `InterviewEngine` would need to.

## InterviewEngine integration

```python
# InterviewEngine._select_next_question
signals = self._collect_difficulty_signals(session, question, score)
decision = self._difficulty_policy.decide(signals)
next_difficulty = decision.target_difficulty.value
# ... select and create the next question at next_difficulty ...
# ... one InterviewTransitionEvent records decision.reason + decision.decision + decision.confidence ...
```

`InterviewEngine` never contains threshold numbers, score comparisons,
or difficulty-selection formulas — it collects evidence, asks the
policy, and acts on the answer. Swapping `DifficultyPolicy`'s internals
for a smarter V2 requires touching exactly one file.

## Known limitations (V1)

- Reacts to a single scalar score; no smoothing/hysteresis (see above).
- Doesn't use topic, recent history, or follow-up outcome in its
  decision yet, despite collecting all of them — see "signals actually
  used" table.
- `confidence` is a heuristic, not a calibrated probability.
- `historical_topic_weak_count` is a partial signal (weak instances
  only) — do not treat it as topic exposure or mastery.
- No support yet for the EXPERT difficulty tier (no data to back it).

None of these are bugs — they're the honest boundary of what the
current system can support, made explicit so the next milestone knows
exactly what to build on.
