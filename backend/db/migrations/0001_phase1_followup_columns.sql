-- Phase 1 migration: add parent/child linkage for follow-up questions.
--
-- WHY: previously a follow-up question's answer was submitted back against
-- the same question_id as the primary question, silently overwriting it.
-- These columns let a follow-up be a distinct, addressable row.
--
-- HOW TO RUN (there is no migration framework in this repo yet — this is
-- a plain, idempotent SQL script):
--   1. Take a full backup/checkpoint of the database first (see
--      docs/PHASE0_PHASE1_REPORT.md, "Database changes" section).
--   2. Run:  psql "$DATABASE_URL" -f backend/db/migrations/0001_phase1_followup_columns.sql
--
-- This script only ADDS nullable columns — it does not modify or delete
-- any existing data, and is safe to run on a database that already has
-- rows in interview_questions.

ALTER TABLE interview_questions
    ADD COLUMN IF NOT EXISTS parent_question_id INTEGER
        REFERENCES interview_questions(id);

ALTER TABLE interview_questions
    ADD COLUMN IF NOT EXISTS is_followup BOOLEAN NOT NULL DEFAULT FALSE;
