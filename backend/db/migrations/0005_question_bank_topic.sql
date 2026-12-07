-- Question Engine Phase 3: structured QuestionBank topic metadata.
-- Adds ONE nullable column. Does not touch any other table, does not
-- populate any row, and does not fabricate a topic for anything.
--
-- WHY: QuestionBank previously had no topic/category column at all --
-- every prior milestone's "topic" was derived by keyword-matching
-- question_text at read time (see services/weakness_classifier.py's
-- resolve_conservative_topic()). This column makes topic an explicit,
-- structured, authoritative property of the question itself, instead
-- of something re-derived from text every time. See
-- docs/QUESTION_ENGINE.md, "Topic taxonomy", for the (intentionally
-- small) set of values this column is expected to hold and why NULL is
-- a first-class, permanent possibility, not a temporary gap.
--
-- HOW TO RUN (same story as 0001-0004 — still no migration framework in
-- this repo, this is a plain, idempotent SQL script):
--   1. Take a full backup/checkpoint of the database first.
--   2. Run:  psql "$DATABASE_URL" -f backend/db/migrations/0005_question_bank_topic.sql
--
-- This script only ADDS a nullable column — it does not modify,
-- backfill, or delete any existing row, and is safe to run on a
-- database that already has QuestionBank rows in it. Every existing
-- row's topic becomes NULL ("no confidently-known topic"), which is
-- the correct, honest value until/unless a human or a separate,
-- explicitly-run step (see 0006_question_bank_topic_backfill.sql)
-- assigns one. Application code (InterviewEngine._eligible_question_candidates)
-- already treats a NULL topic as "unknown" -- it never substitutes a
-- fabricated default (no "General").
--
-- ROLLBACK: dropping this column is itself safe and non-destructive to
-- any other data (no other table references it):
--   ALTER TABLE question_bank DROP COLUMN IF EXISTS topic;
-- Application code added in this milestone degrades gracefully if the
-- column is absent only in the sense that it would error on a missing
-- column -- this rollback is only intended to be run together with
-- reverting the corresponding application-code commit, not independently
-- while the new code is deployed.

ALTER TABLE question_bank
    ADD COLUMN IF NOT EXISTS topic VARCHAR;

CREATE INDEX IF NOT EXISTS ix_question_bank_topic ON question_bank (topic);
