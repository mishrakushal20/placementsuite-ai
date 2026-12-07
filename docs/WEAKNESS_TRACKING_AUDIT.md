# Weakness Tracking — Audit (pre-milestone)

Inspected before writing any new code, per the milestone brief.

## Current system

**`services/weakness_service.py`** — four functions, all still needed and left untouched by this milestone:

- `save_weak_area(db, user_id, topic, score)` — inserts one `UserWeakArea` row. Called from exactly one place: `InterviewEngine.process_answer`, only on the branch where `score < 5`. **There is no corresponding "strong area" save anywhere in the codebase** — `UserWeakArea` is a weak-only log, never a full performance record. This was already flagged in the DifficultyPolicy milestone's docs as a partial signal; this audit confirms it's the only place that writes to this table.
- `extract_topic(question_text)` — a 3-keyword classifier: returns `"Python"`, `"SQL"`, or `"Machine Learning"` if that literal phrase appears in the question text (case-insensitive), else returns the string `"General"` as a catch-all default.
- `get_user_weak_areas(db, user_id)` — all rows for a user, newest first.
- `get_top_weak_topic(weak_areas)` / `get_weak_topics_list(weak_areas)` — frequency/uniqueness helpers over the above.

## Where topic names actually come from

**Not from `QuestionBank`.** Checked the schema directly: neither `QuestionBank` nor `InterviewQuestion` has a `topic` or `category` column at all. The only topic source in the entire system is `extract_topic()`'s keyword match against the raw question text.

**`"General"` is a manufactured default, not a real classification.** It's returned whenever none of the three hardcoded keywords match — which is most questions in a general backend/technical question bank. Treating `"General"` as if it were a specific topic (which the current system does — it gets stored in `UserWeakArea.topic` and surfaced in `/roadmap`'s `weak_topics` list) is exactly the kind of topic fabrication this milestone's brief warns against. This is a pre-existing issue, not something introduced by this audit.

## All callers

| Caller | Function(s) used | Purpose |
|---|---|---|
| `InterviewEngine.start` | `get_user_weak_areas`, `get_top_weak_topic` | weak-topic routing (disabled by default since Phase 1 — `ENABLE_WEAK_TOPIC_ROUTING`) |
| `InterviewEngine.process_answer` | `extract_topic`, `save_weak_area` | logs a weak area when `score < 5` |
| `InterviewEngine._select_next_question` | `get_user_weak_areas`, `get_top_weak_topic` | same weak-topic routing, disabled by default |
| `InterviewEngine._collect_difficulty_signals` | direct `UserWeakArea` query (not via weakness_service) | `historical_topic_weak_count` signal for `DifficultyPolicy` (documented there as a partial signal) |
| `routes/profile_routes.py` (`GET /roadmap`) | `get_user_weak_areas`, `get_weak_topics_list` | public API — returns weak topics + a hardcoded roadmap per topic (`services/roadmap_service.py`) |

**A second, independent topic classifier exists in `services/report_service.py`** (used by `GET /report`), inline, not reusing `weakness_service.extract_topic` at all — it has its own near-identical but separately-maintained if/elif chain over `q.question_text.lower()`. The two classifiers happen to agree today (same three keywords, same fallback), but they are two separate pieces of code that could silently diverge. This is a real, pre-existing inconsistency. **Out of scope for this milestone** (the brief is explicit: no unrelated changes, no broad rewrite) — flagged here so it isn't mistaken for something this milestone introduced or missed fixing.

## What can be reused

- `UserWeakArea`'s table and every function in `weakness_service.py`, unchanged — `/roadmap` must keep working exactly as it does today.
- The general persistence pattern (denormalized `user_id`, simple flat rows) used elsewhere in this codebase (`UserWeakArea` itself, `AnswerEvaluation`/`EvaluationEvidenceItem` from the previous milestone) — the new table follows the same shape.

## What should be refactored (in this milestone, additively)

Nothing about the *existing* code is refactored — see "UserWeakArea compatibility" in the main report. What's added is a **new, separate, evidence-backed classification path** that:
- never uses `"General"` as if it were a real topic (see `resolve_conservative_topic` — same keyword table, but returns `None` instead of `"General"`),
- classifies each `EvaluationResult` dimension independently instead of collapsing everything into one score-based weak/strong verdict,
- and records strength signals for the first time, not just weakness.

## What is unsafe/inaccurate (in the current system, left as-is)

1. `"General"` presented as a specific topic in `/roadmap`'s response.
2. No strength ever recorded — a topic a candidate has since mastered still shows up in their weak-area history forever, with no counterbalancing signal.
3. Two independent, divergent-risk topic classifiers (`weakness_service.extract_topic` vs. `report_service`'s inline logic).
4. A single answer score collapses correctness, relevance, and completeness into one weak/strong judgment — exactly what the Evaluation/Evidence Engine milestone already started separating out, but `weakness_service` doesn't consume that separation at all yet.

None of these are fixed in this milestone — fixing (1)-(3) would touch `report_service.py`/`roadmap_service.py`, both explicitly out of scope ("no unrelated changes"). They're documented so a future milestone (Candidate Intelligence / Question Engine) knows they exist.

## What remains deferred

- Reconciling `report_service.py`'s topic classifier with `weakness_service.extract_topic`.
- Giving `QuestionBank`/`InterviewQuestion` a real topic/category column (would let topic attribution come from question metadata instead of text-sniffing — this is Question Engine territory, explicitly out of scope here).
- Aggregating the new `WeaknessSignal` rows into a mastery estimate (this milestone only records structured signals; aggregation/trend analysis is future work, likely the "distinguish one-off vs. persistent weakness" goal from the master documentation).
