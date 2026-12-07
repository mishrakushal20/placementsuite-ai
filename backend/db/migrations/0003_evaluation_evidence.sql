-- Evaluation/Evidence Engine milestone: structured evaluation + evidence
-- persistence. Two new tables, no existing table modified.
--
-- HOW TO RUN (same story as 0001/0002 — still no migration framework in
-- this repo, this is a plain, idempotent SQL script):
--   1. Take a full backup/checkpoint of the database first.
--   2. Run:  psql "$DATABASE_URL" -f backend/db/migrations/0003_evaluation_evidence.sql
--
-- Safe to run on a database that already has interview data in it.

CREATE TABLE IF NOT EXISTS answer_evaluations (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL,
    session_id INTEGER NOT NULL REFERENCES interview_sessions(id),
    question_id INTEGER NOT NULL REFERENCES interview_questions(id),
    strategy_name VARCHAR NOT NULL,
    overall_score INTEGER NOT NULL,
    confidence FLOAT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_answer_evaluations_user_id
    ON answer_evaluations (user_id);

CREATE TABLE IF NOT EXISTS evaluation_evidence_items (
    id SERIAL PRIMARY KEY,
    evaluation_id INTEGER NOT NULL REFERENCES answer_evaluations(id),
    user_id INTEGER NOT NULL,
    session_id INTEGER NOT NULL REFERENCES interview_sessions(id),
    question_id INTEGER NOT NULL REFERENCES interview_questions(id),
    evidence_type VARCHAR NOT NULL,
    source VARCHAR NOT NULL,
    content TEXT NOT NULL,
    value FLOAT,
    confidence FLOAT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_evaluation_evidence_items_user_id
    ON evaluation_evidence_items (user_id);

CREATE INDEX IF NOT EXISTS ix_evaluation_evidence_items_evaluation_id
    ON evaluation_evidence_items (evaluation_id);
