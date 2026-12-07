-- Question Engine Phase 3: OPTIONAL, EXPLICIT backfill of
-- question_bank.topic for EXISTING rows.
--
-- THIS IS NOT PART OF THE SCHEMA MIGRATION (0005) AND IS NOT RUN
-- AUTOMATICALLY BY ANYTHING. Run it only as a separate, deliberate
-- decision, after reviewing what it will do (see the dry-run SELECT
-- below) -- per the milestone brief: "Do NOT blindly populate every
-- row... If safe automated population cannot be established from
-- existing data, keep existing rows NULL."
--
-- WHAT RULE THIS USES, AND WHY IT IS SAFE TO CALL "CONFIDENT":
-- This applies the exact same 3-keyword rule already trusted
-- elsewhere in this codebase for topic attribution --
-- services/weakness_classifier.py's resolve_conservative_topic() --
-- with the exact same precedence (python checked before sql before
-- "machine learning") and the exact same three output labels
-- ("Python" / "SQL" / "Machine Learning"). It is not a new or weaker
-- rule invented for this migration; it is the one rule this system
-- has already relied on for weakness-signal topic attribution since
-- the Weakness Tracking milestone. Anything that rule would call
-- "unknown" (returns None), this backfill leaves NULL -- it never
-- invents a topic the existing rule wouldn't also confidently assign,
-- and it NEVER writes the legacy "General" fallback.
--
-- WHAT THIS DOES NOT DO:
--   * Does not touch any row that already has a non-NULL topic
--     (idempotent AND non-destructive to any manually-curated value --
--     see the "WHERE topic IS NULL" guard on every UPDATE below).
--   * Does not guess a topic for a row whose text matches none of the
--     three keywords -- that row's topic stays NULL, permanently,
--     until/unless a human assigns one directly.
--   * Does not add a 4th category or any speculative label.
--
-- HOW TO RUN:
--   1. Take a full backup/checkpoint of the database first.
--   2. RECOMMENDED: run the dry-run SELECT below first and read the
--      output -- confirm you're comfortable with exactly which rows
--      would be labeled and with what, before running any UPDATE.
--   3. Run:  psql "$DATABASE_URL" -f backend/db/migrations/0006_question_bank_topic_backfill.sql

-- ── Dry run (read-only; always safe to run, inspect, and discard) ──
-- SELECT id, difficulty, question_text,
--        CASE
--            WHEN question_text ILIKE '%python%'           THEN 'Python'
--            WHEN question_text ILIKE '%sql%'               THEN 'SQL'
--            WHEN question_text ILIKE '%machine learning%'  THEN 'Machine Learning'
--            ELSE NULL
--        END AS would_be_topic
-- FROM question_bank
-- WHERE topic IS NULL
-- ORDER BY id;

-- ── Actual backfill (only rows currently NULL; precedence matches
--    resolve_conservative_topic() exactly: python, then sql, then
--    "machine learning") ──

UPDATE question_bank
SET topic = 'Python'
WHERE topic IS NULL
  AND question_text ILIKE '%python%';

UPDATE question_bank
SET topic = 'SQL'
WHERE topic IS NULL
  AND question_text ILIKE '%sql%';

UPDATE question_bank
SET topic = 'Machine Learning'
WHERE topic IS NULL
  AND question_text ILIKE '%machine learning%';

-- Every row that still has topic IS NULL after this means exactly what
-- it always meant: no confident topic could be assigned. That is the
-- correct, final state for those rows -- not a gap waiting to be
-- filled by a future keyword expansion, and never auto-converted to a
-- fabricated "General" bucket anywhere downstream (see
-- services/interview_engine.py's _eligible_question_candidates and
-- QuestionSelectionPolicy, both of which treat topic=None as strictly
-- "no preference can match here", never a wildcard or a default).
