-- Evidence-Backed Weakness Tracking milestone: one new, additive table.
-- Does not modify user_weak_areas or any other existing table — the
-- legacy UserWeakArea system keeps working unchanged (see
-- docs/WEAKNESS_TRACKING.md, "UserWeakArea compatibility").
--
-- HOW TO RUN (same story as 0001-0003 — still no migration framework in
-- this repo, this is a plain, idempotent SQL script):
--   1. Take a full backup/checkpoint of the database first.
--   2. Run:  psql "$DATABASE_URL" -f backend/db/migrations/0004_weakness_signals.sql
--
-- Safe to run on a database that already has interview data in it.

CREATE TABLE IF NOT EXISTS weakness_signals (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL,
    session_id INTEGER NOT NULL REFERENCES interview_sessions(id),
    question_id INTEGER NOT NULL REFERENCES interview_questions(id),
    evaluation_id INTEGER REFERENCES answer_evaluations(id),
    topic VARCHAR,
    source VARCHAR NOT NULL,
    classification VARCHAR NOT NULL,
    evidence_value FLOAT,
    evidence_description TEXT,
    confidence FLOAT,
    confidence_basis VARCHAR NOT NULL DEFAULT 'heuristic',
    reason TEXT NOT NULL,
    persistence_scope VARCHAR NOT NULL DEFAULT 'session',
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_weakness_signals_user_id
    ON weakness_signals (user_id);

CREATE INDEX IF NOT EXISTS ix_weakness_signals_topic
    ON weakness_signals (topic);
