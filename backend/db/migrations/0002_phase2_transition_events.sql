-- Phase 2 (InterviewEngine milestone) migration: adds the transition
-- audit table InterviewEngine writes one row to per decision it makes.
--
-- HOW TO RUN (same story as 0001 — there is still no migration
-- framework in this repo, this is a plain, idempotent SQL script):
--   1. Take a full backup/checkpoint of the database first.
--   2. Run:  psql "$DATABASE_URL" -f backend/db/migrations/0002_phase2_transition_events.sql
--
-- This script only CREATES a new table — it does not modify or delete
-- any existing data, and is safe to run on a database that already has
-- interview data in it.

CREATE TABLE IF NOT EXISTS interview_transition_events (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES interview_sessions(id),
    question_id INTEGER REFERENCES interview_questions(id),
    previous_stage VARCHAR,
    new_stage VARCHAR,
    transition_type VARCHAR NOT NULL,
    reason TEXT NOT NULL,
    score INTEGER,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_interview_transition_events_transition_type
    ON interview_transition_events (transition_type);
