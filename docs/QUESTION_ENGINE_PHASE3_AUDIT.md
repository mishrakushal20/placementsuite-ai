# Question Engine — Phase 3 Audit (pre-implementation)

Inspected before any schema or code change, per the milestone brief.

## `QuestionBank` model

```python
class QuestionBank(Base):
    __tablename__ = "question_bank"
    id = Column(Integer, primary_key=True, index=True)
    role = Column(String, index=True)
    difficulty = Column(String)
    question_text = Column(Text, nullable=False)
    expected_keywords = Column(Text)
```

No `topic` column today — confirmed identical to every prior audit's finding on this table.

## All `QuestionBank` creation paths

A repo-wide search (`grep -rn "QuestionBank(" --include=*.py .`) finds exactly **two** places `QuestionBank` rows are ever constructed:

1. `db/models.py` — the class definition itself (not a creation path).
2. `backend/tests/conftest.py`'s `seed_questions()` helper — the **only** place in the entire repo, production or test, that inserts `QuestionBank` rows.

**There is no admin route, CLI, script, or seed-data file anywhere in this repository that creates `QuestionBank` rows for a real deployment.** No `routes/*.py` file references `QuestionBank` at all. This means the production question bank is populated entirely outside this codebase (direct DB access, an external tool, or a one-off import not checked in here) — confirmed by grepping `routes/` and the whole tree for any seed/fixture/CSV/JSON file; none exists.

## Existing production/dev rows

**Not accessible from this session.** This environment has no connection to any real database — only the local SQLite test database created fresh per test run via `Base.metadata.create_all()`. I cannot determine the actual row count, content, or topic-classifiability of any real `QuestionBank` table. This is stated plainly rather than guessed at: **the migration and population logic in this milestone must be written to be safe for an unknown, unseen set of existing rows** — it can describe and apply a deterministic rule, but cannot be validated here against real data. This is called out again in "Limitations" in the completion report.

## Topic extraction/classification helpers — full inventory

Three independent, never-reconciled keyword classifiers exist today, each with its own purpose and its own (identical) 3-keyword vocabulary:

| Classifier | Location | Used for | Returns for unmatched text |
|---|---|---|---|
| `resolve_conservative_topic()` | `services/weakness_classifier.py` | `WeaknessSignal.topic`, and (Phase 1/2) `QuestionCandidate.topic` for selection | `None` |
| `extract_topic()` | `services/weakness_service.py` | Legacy `UserWeakArea.topic` (via `save_weak_area`), and `DifficultyPolicy`'s `historical_topic_weak_count` signal | `"General"` (legacy fabricated bucket — by design, untouched) |
| Inline classifier in `report_service.py` | `services/report_service.py`, lines ~32-39 | `/report`'s topic-level score breakdown | Falls through to a literal, uncategorized bucket (pre-existing, documented, unreconciled — see `docs/WEAKNESS_TRACKING_AUDIT.md`) |

All three recognize exactly the same three keywords — `"python"`, `"sql"`, `"machine learning"` — mapping to the same three label strings — `"Python"`, `"SQL"`, `"Machine Learning"`. This is not a coincidence to preserve; it is the natural, minimal, already-agreed vocabulary this milestone's taxonomy should reuse (see "Taxonomy" in the completion report) rather than inventing a fourth, incompatible one.

`roadmap_service.generate_roadmap(weak_topics)` consumes topic strings produced by `extract_topic()`/`UserWeakArea` (via `weakness_service.get_weak_topics_list`) — it has no dependency on `QuestionBank` at all, and its `else` branch already tolerates any unrecognized topic string gracefully. **Confirmed: no code path in `roadmap_service.py` reads `QuestionBank.topic`, so it cannot be broken by this migration.**

`report_service.py`'s inline classifier operates on `InterviewQuestion.question_text` (the text of the question actually asked, copied at creation time) — never on `QuestionBank.topic` directly. **Confirmed: no direct dependency on `QuestionBank`'s schema; not touched by this migration**, consistent with the brief's instruction not to modify it absent a proven break.

## `resolve_conservative_topic()` — all callers (full list)

```
services/interview_engine.py:697   topic_hint=resolve_conservative_topic(question.question_text)   # context evidence field, informational
services/interview_engine.py:820   topic=resolve_conservative_topic(row.question_text)               # QuestionCandidate.topic — THE call this milestone changes
services/interview_engine.py:999   topic = resolve_conservative_topic(question.question_text)        # feeds WeaknessClassifier.classify() -> WeaknessSignal.topic
```

Plus direct unit tests in `tests/test_weakness_classifier.py` and one diagnostic read in `tests/test_question_engine_phase2.py`. Three real call sites, two distinct purposes:

1. **Candidate topic resolution** (`_eligible_question_candidates`, line 820) — this is the one Phase 3 must stop using for `QuestionBank` rows, since `QuestionBank.topic` becomes authoritative there.
2. **Weak-signal topic resolution** (`topic_hint` at line 697, and the real signal-producing call at line 999) — both resolve the topic of the **just-answered question** (an `InterviewQuestion`, not a `QuestionBank` row) for the purpose of writing `WeaknessSignal.topic`. `InterviewQuestion` has no `topic` column and this milestone does not add one — an asked question's text is a copy taken at creation time, and nothing in this milestone's scope proposes carrying `QuestionBank.topic` forward onto `InterviewQuestion` at creation. **This remains `resolve_conservative_topic()`'s genuine, continuing purpose** — it is not being replaced here, only narrowed to no longer also serve candidate-topic resolution.

## `QuestionSelectionPolicy`

Re-read in full (`services/question_selection_policy.py`). Confirmed unchanged since Phase 2 and confirmed to need **zero contract changes** for Phase 3: it already consumes `QuestionCandidate.topic` as an opaque, already-resolved string, with no idea where that string came from. Phase 3's entire change is upstream, in what `_eligible_question_candidates()` puts into `QuestionCandidate.topic` — not in the policy itself.

## Weakness aggregation (`_sufficiently_weak_topics`)

Re-read in full. Already produces plain topic strings from `WeaknessSignal.topic` (itself populated via `resolve_conservative_topic()` against the *answered* question's text, not `QuestionBank`). This method requires no change — it already returns exact strings from the same small vocabulary (`"Python"`/`"SQL"`/`"Machine Learning"`/`None`, with `None` already filtered out). The one thing Phase 3 must guarantee is that when this string is later compared against `QuestionCandidate.topic`, both sides mean the same taxonomy — true as long as `QuestionBank.topic` is populated (whether by migration or going forward) using the identical label strings.

## `/report` and `/roadmap` topic handling

Covered above — neither reads `QuestionBank.topic`. No code change required or made to `report_service.py` or `roadmap_service.py`, consistent with the brief ("do not modify unless the audit proves a direct break").

## Migrations / database initialization

`main.py` calls `Base.metadata.create_all(bind=engine)` at startup. SQLAlchemy's `create_all` only creates tables that do not yet exist — it does **not** add new columns to a table that already exists in the target database. Since `question_bank` already exists in any real deployment, a new `topic` column requires an explicit `ALTER TABLE` migration (matching the existing pattern in `db/migrations/0001`-`0004`), not reliance on `create_all`. The local SQLite test database is recreated from scratch per test (`fresh_database` fixture, `drop_all`+`create_all`), so test coverage exercises the ORM model's column definition directly and does not exercise the SQL migration script itself — consistent with how `0001`-`0004` already work.

## Tests depending on `QuestionBank` structure

Only `tests/conftest.py`'s `seed_questions()` constructs `QuestionBank` rows, using keyword arguments (`role=`, `difficulty=`, `question_text=`, `expected_keywords=`). Adding a new, nullable `topic` column is additive and keyword-based — **zero existing test breaks from the column's addition alone.** `seed_questions()` itself will be extended (not replaced) with an optional `topic=None` parameter so new Phase 3 tests can seed a structured topic without disturbing any existing call (which will continue to omit it and get `topic=None`, exactly their current implicit behavior).

## Conclusion / what Phase 3 actually has to build

1. A nullable `QuestionBank.topic` column + a plain `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` migration (`0005`), following the exact existing pattern — no `create_all` reliance.
2. A small, explicit, documented taxonomy — reusing the exact three labels (`"Python"`, `"SQL"`, `"Machine Learning"`) all three existing classifiers already agree on, rather than inventing a fourth vocabulary.
3. `_eligible_question_candidates()` changed so `QuestionCandidate.topic` comes from `row.topic` (the structured column) when present, and is `None` otherwise — **no longer falling back to `resolve_conservative_topic(row.question_text)` for `QuestionBank` rows.** `resolve_conservative_topic()` keeps its two other call sites (weak-signal topic resolution) unchanged.
4. A documented, deterministic, non-destructive population rule for the migration (see the completion report, "Existing-data migration/population results") — since no real data is visible from this session, the rule is written to be safe for an unknown row set rather than tuned to specific rows.
5. No change to `QuestionSelectionPolicy`, `report_service.py`, `roadmap_service.py`, `weakness_service.py`'s `extract_topic()`, or `DifficultyPolicy`.
