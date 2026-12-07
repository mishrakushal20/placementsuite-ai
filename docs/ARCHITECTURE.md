# Architecture — InterviewEngine Milestone

This supersedes the architecture description implicit in `docs/CURRENT_STATE_AUDIT.md` for the interview-transition subsystem specifically. Everything else in that audit (resume pipeline, weakness aggregation, reporting) is unchanged.

## Before

```
POST /interview/answer  ──┐
                           ├─▶ route handler contains: claim, gibberish/
POST /interview/next    ──┘    meaningless checks, evaluation call, weak-
                                area save, failure-fallback question
                                selection, follow-up creation, adaptive
                                difficulty, next-question selection,
                                completion — TWO separate, divergent
                                implementations of "what happens next"
```

Two routes, two partial state machines, no single place that owned a transition, no audit trail of what the system decided or why.

## After

```
POST /interview/start   ──┐
POST /interview/answer  ──┼──▶ InterviewEngine ──▶ ValidationService (proposes validity)
POST /interview/next     ─┘         │                EvaluationService (proposes a score)
      (deprecated,                  │                QuestionService (proposes eligible questions)
       delegates to                 │                FollowupService (proposes follow-up text)
       engine.legacy_               │                WeaknessService (records performance)
       advance_deprecated)          │
                                     ▼
                          InterviewTransitionResult
                                     │
                                     ▼
                    routes/interview_routes.py serializes
                    the result into the existing JSON shape
```

One engine. One transition contract (`InterviewTransitionResult`). Every decision writes an `InterviewTransitionEvent` row. Routes contain zero business logic — they authenticate, call one engine method, and serialize the result.

## State transition diagram

```
                         ┌────────────────────┐
                         │  session started    │
                         │  (first primary Q)  │
                         └──────────┬──────────┘
                                    │
                    answer submitted (atomic claim)
                                    │
                 ┌──────────────────┼──────────────────┐
                 │                  │                   │
           gibberish /        evaluated OK        already completed
           meaningless               │             (safe no-op)
                 │                   │                   │
                 ▼                   │                   ▼
              RETRY                  │              COMPLETED
        (failure_count++)            │           (no state change)
                                      │
                     ┌────────────────┼─────────────────────┐
                     │                │                      │
              3 consecutive     score < 5 AND          score >= 5 OR
               failures      question.is_followup     already a follow-up
                     │           is False                     │
                     ▼                │                       │
          switch question ─┐          ▼                       │
          (pool available) │     FOLLOW_UP            ┌───────┴────────┐
                     │      │   (one child Q,          │                │
                     ▼      │    max 1 per primary)    │                │
              NEXT_QUESTION │          │          more questions   pool exhausted /
                     │      │          │           available         count reached
              pool exhausted        answer            │                │
                     │           submitted             ▼                ▼
                     ▼           to follow-up    NEXT_QUESTION     COMPLETED
                COMPLETED           │             (adaptive
                                     └────────────► difficulty)
                                     (never chains into a 2nd follow-up)
```

Every arrow above is one `InterviewEngine` method/branch, and every terminal node writes exactly one `InterviewTransitionEvent`.

## Service boundaries (unchanged responsibilities, now actually enforced)

| Service | Responsibility | May it mutate interview state? |
|---|---|---|
| `ValidationService` | is this answer gibberish/meaningless? | No — proposes a boolean |
| `EvaluationService` | structured evaluation (score, dimensions, evidence) via a pluggable `EvaluationStrategy` (default: `LegacyEvaluationStrategy`) | No — proposes an `EvaluationResult` |
| `QuestionService` | eligible next questions (legacy `random.choice`-based; still used by weak-topic-routing and deprecated `/next` paths) | No — proposes candidates |
| `QuestionSelectionPolicy` | deterministically select among caller-supplied `QuestionBank` candidates (the two default, non-legacy call sites) | No — proposes a `QuestionSelectionDecision`; never touches the DB |
| `FollowupService` | follow-up question text | No — proposes text |
| `WeaknessService` | record/aggregate legacy weak-area performance | Writes its own table only, not session/question state |
| `WeaknessClassifier` | classify AVAILABLE evaluation dimensions into evidence-backed strength/weakness signals | No — proposes `WeaknessDecision`s; `InterviewEngine` persists them |
| `DifficultyPolicy` | recommend a target difficulty from performance signals | No — proposes a `DifficultyDecision`; never touches the DB |
| `InterviewEngine` | **owns every transition** | **Yes — the only one that does** |

`ReportService` is not part of this milestone (see remaining technical debt in the milestone reports).

### DifficultyPolicy's place in the answer flow

```
InterviewEngine._select_next_question
        │
        ▼
_collect_difficulty_signals(session, question, score)   ← real data only
        │
        ▼
   PerformanceSignals  ──────▶  DifficultyPolicy.decide()  ──────▶  DifficultyDecision
        │                                                                │
        │                                                                ▼
        │                                               target_difficulty, decision,
        │                                               reason, evidence, confidence
        ▼
InterviewEngine acts on target_difficulty (selects/creates the next
question), and folds decision.reason + decision.decision + confidence
into the SAME InterviewTransitionEvent the transition already writes —
no duplicate event.
```

`InterviewEngine` never contains a threshold number or a score
comparison for difficulty — that logic lives entirely in
`services/difficulty_policy.py`. See `docs/DIFFICULTY_POLICY.md` for the
full decision contract, current vs. deferred signals, and known V1
limitations.

## Database

New table: `interview_transition_events` (see `db/migrations/0002_phase2_transition_events.sql`). One row per engine decision: `session_id`, `question_id` (nullable), `previous_stage`, `new_stage`, `transition_type`, `reason`, `score`, `created_at`.

This is intentionally lightweight — it is not the full "Evidence System" the product documentation describes for a later phase (structured evaluation evidence, missing concepts, etc.). It only answers "what did the engine decide, when, and why."

`interview_questions.current_stage`-driven multi-stage flows are not implemented yet — the only real stage change today is `intro -> completed`, represented as a `COMPLETED` transition. `TransitionType.STAGE_TRANSITION` is defined in the enum for the future multi-stage planner but is not yet emitted.

## Difficulty decisions

See the "DifficultyPolicy's place in the answer flow" diagram above, and `docs/DIFFICULTY_POLICY.md` for the full decision contract, current vs. deferred signals, and known V1 limitations. In short: `InterviewEngine` collects real signals, `DifficultyPolicy` decides, `InterviewEngine` acts — the threshold formula lives in exactly one file, and V1 is explicitly a fallback, not the final adaptive system.

## Evaluation and evidence

```
Answer → EvaluationStrategy.evaluate() → EvaluationResult (dimensions + evidence + V1 score/feedback)
       → InterviewEngine persists (AnswerEvaluation + EvaluationEvidenceItem rows)
       → InterviewEngine._collect_difficulty_signals() maps AVAILABLE dimensions onto PerformanceSignals
       → DifficultyPolicy.decide() — unchanged, still only reacts to latest_score
       → InterviewEngine performs the transition, attaches `evaluation` to the InterviewTransitionResult
       → routes/interview_routes.py adds it to the API response as an additive `evaluation` key
```

`EvaluationService`/`EvaluationStrategy` remain pure proposers — like every other service in the table above, they never mutate interview state. `LegacyEvaluationStrategy` is a byte-for-byte-verified port of the original scoring formula; see `docs/EVALUATION_ENGINE.md` for the full dimension/evidence model, what's genuinely available vs. deferred, and the strategy abstraction a future LLM-based evaluator plugs into without touching `InterviewEngine`, `DifficultyPolicy`, or the API contract.

## Weakness/strength signals

```
EvaluationResult → WeaknessClassifier.classify() → List[WeaknessDecision]
                 → InterviewEngine persists each as a WeaknessSignal row (new, additive)
                 → legacy extract_topic() + save_weak_area() still run too, unchanged (UserWeakArea, /roadmap)
```

`WeaknessClassifier` is pure/stateless, like `DifficultyPolicy` — no DB access, no influence on transitions. It never produces a decision for a `DEFERRED` dimension, and never fabricates a topic (returns `None` instead of the legacy `"General"` catch-all). See `docs/WEAKNESS_TRACKING.md` for the full classification rules, the `WeaknessDecision` contract, and the `UserWeakArea` compatibility approach (fully preserved, unchanged, running alongside the new system).

## Question selection

```
DifficultyPolicy.decide() → target_difficulty
        │
        ▼
InterviewEngine._eligible_question_candidates(role, target_difficulty)
        │                              (QuestionBank rows → QuestionCandidate views)
        ▼
QuestionSelectionContext (asked-question texts, topic_hint, weak_topics — evidence only)
        │
        ▼
QuestionSelectionPolicy.select() ──────▶ QuestionSelectionDecision (deterministic, lowest-id tie-break)
        │
        ▼
InterviewEngine creates the InterviewQuestion row, advances
current_question/asked_questions, commits, records one
InterviewTransitionEvent combining both decisions' reasons.
```

`QuestionSelectionPolicy` is pure/stateless like `DifficultyPolicy` and
`WeaknessClassifier` — no DB handle in its signature, no mutation of the
context or candidates it's given, deterministic for identical input
(lowest-id tie-break, replacing `random.choice`). It only replaces
selection at the two default call sites (`start()`'s default branch and
`_select_next_question`'s default branch); the weak-topic-routing branch
(`ENABLE_WEAK_TOPIC_ROUTING`, disabled by default), the failure-fallback
escape hatch, and the deprecated `/interview/next` path are untouched.
Weakness-signal evidence (`_sufficiently_weak_topics`, using
`COUNT(DISTINCT question_id)` so a single answer's multiple weak
dimensions can't count as multiple independent signals) is computed and
surfaced but does not yet bias selection — see `docs/QUESTION_ENGINE.md`
for the full contract, algorithm, and explicitly out-of-scope items.

**Question Engine Phase 2** adds exactly one opt-in wrinkle to this
flow, gated by `ENABLE_WEAKNESS_AWARE_SELECTION` (off by default, same
pattern as `ENABLE_WEAK_TOPIC_ROUTING`): when on, `_select_next_question`
passes the first sufficiently-weak topic as `QuestionSelectionContext.preferred_topic`
instead of always leaving it `None`. `QuestionSelectionPolicy` itself is
unmodified — the policy already supported `preferred_topic` as a
preference with deterministic fallback since Phase 1. See
`docs/QUESTION_ENGINE.md`, "Opt-in weakness-aware selection (Phase 2)",
for the full behavior, safeguards, and limitations.

**Question Engine Phase 3** changes where `QuestionCandidate.topic`
comes from: `_eligible_question_candidates()` now reads the structured,
nullable `QuestionBank.topic` column directly, instead of calling
`resolve_conservative_topic(row.question_text)`. Nothing else in the
diagram above changes — `QuestionSelectionPolicy` still just compares
opaque topic strings, and `resolve_conservative_topic()` keeps its
other job (resolving the *answered* question's topic for
`WeaknessSignal.topic`). See `docs/QUESTION_ENGINE.md`, "Structured
topic metadata (Phase 3)", for the taxonomy, migration, and
compatibility details.

**Question Engine Phase 4** adds a new layer *before* this diagram, not
inside it: `services/question_bank_authoring.py` governs how a
`QuestionBank` row comes to exist (structured input contract, explicit
validation, deterministic `(role, difficulty, question_text)` duplicate
detection, a dry-run-capable `import_questions()`), never how one is
selected. `QuestionSelectionPolicy`, `InterviewEngine`, and everything
else in this diagram are unmodified. The one existing creation path,
`tests/conftest.py`'s `seed_questions()`, now routes through this same
validation rather than constructing rows directly. See
`docs/QUESTION_ENGINE.md`, "Question Engine — Phase 4: QuestionBank
Authoring & Validation Foundation", for the full contract.

**Question Engine Phase 5** adds `backend/scripts/import_questions_cli.py`,
an operator-facing wrapper that parses a JSON file and calls the Phase 4
`import_questions()` unchanged (dry-run by default, `--apply` to write).
It sits entirely outside the request/selection path. See
`docs/QUESTION_ENGINE.md`, "Phase 5: CLI-Based QuestionBank Import".
