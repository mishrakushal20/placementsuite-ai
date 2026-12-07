# PostgreSQL Verification Runbook — Phase 3 Topic Migration/Backfill and Phase 5 Question Importer

**Status: prepared, and rehearsed once on a throwaway PostgreSQL 16 in a sandbox with synthetic data (Appendix A). It has NOT been run against your staging or production database.** The sandbox rehearsal confirms the commands and expected outputs below behave as written on PostgreSQL 16.15; it does not prove anything about your server's version, extensions, roles, hosting or data. **Your first staging run is still the real rehearsal; treat any mismatch as a stop condition.**

Legend used on every command:

| tag | meaning |
|---|---|
| **[R]** | read-only: cannot change the database |
| **[W-schema]** | creates/alters schema objects |
| **[W-data]** | inserts/updates/deletes rows |
| **[W-local]** | writes only a file on your machine |

---

## 0. Rules of engagement

1. **Staging first, always.** Nothing in sections 4–6 touches production until section 6's gates pass.
2. **No verified backup, no write.** Every `[W-*]` step is blocked until section 3 is complete.
3. **Stop on any surprise** (an error, a count that differs from what you predicted, an unexpected host name). Do not "fix forward"; restore or ask.
4. **One operator, one window.** No second importer, no concurrent migration (the system has no unique constraint on questions by design, so two writers can create duplicates).
5. Do not paste real connection strings, passwords or `.env` contents into chats, tickets or logs.

---

## 1. Findings from auditing the actual files (read these first)

### 1.1 What each script really does

| file | operations | notes |
|---|---|---|
| `0005_question_bank_topic.sql` | `ALTER TABLE question_bank ADD COLUMN IF NOT EXISTS topic VARCHAR;` then `CREATE INDEX IF NOT EXISTS ix_question_bank_topic` | Idempotent, additive. Existing rows get `NULL`. No `BEGIN/COMMIT` inside the file. Index name matches what SQLAlchemy would generate (`index=True`). |
| `0006_question_bank_topic_backfill.sql` | three `UPDATE question_bank SET topic=… WHERE topic IS NULL AND question_text ILIKE '%…%'` in order python → sql → machine learning | The dry-run `SELECT` is **commented out** in the file (you must copy it). Idempotent; never overwrites a non-NULL topic. No `BEGIN/COMMIT`, no record of which rows it changed. |
| `import_questions_cli.py` | see section 1.2 | Dry-run is the default. |

### 1.2 What the CLI really does against PostgreSQL

* Reads `DATABASE_URL` via `core.config` (fails fast if unset). **`core.config` calls `load_dotenv()`**, so a `backend/.env` file silently supplies `DATABASE_URL` if the variable isn't already exported. An exported variable wins over `.env`.
* Whole file is validated **before any database access** (fix `399403d`). Invalid input → exit 3, no connection at all.
* **Dry-run:** checks `question_bank` exists (inspector, read-only), then runs `SELECT`s for duplicate detection, then `rollback()`. No `create_all`, no commit.
* **`--apply`:** runs `Base.metadata.create_all()` first. **On PostgreSQL this creates every missing application table, not only `question_bank`**, and never adds a column to an existing table. Then `import_questions()` flushes row by row and commits once (all-or-nothing).
* Errors: `SQLAlchemyError` during the run → rollback, exit 4, only the exception class name is printed.

### 1.3 PostgreSQL-specific risks found (ranked)

| # | risk | evidence | mitigation in this runbook |
|---|---|---|---|
| R1 | **Default driver mismatch.** With an unpinned `sqlalchemy`, a fresh install can resolve SQLAlchemy 2.1+, where a plain `postgresql://` URL selects the **psycopg (v3)** driver, but `requirements.txt` installs only `psycopg2-binary`. In the sandbox's SQLAlchemy 2.1.1, `create_engine("postgresql://…")` raised `ModuleNotFoundError: No module named 'psycopg'`. | local non-connecting check | Use an explicit `postgresql+psycopg2://` app URL (section 2.3), and confirm `python -c "import psycopg2"` in the environment you run from. |
| R2 | **`postgres://` scheme** (common in managed-host dashboards) is rejected by SQLAlchemy 2.x: `NoSuchModuleError: Can't load plugin: sqlalchemy.dialects:postgres`. | local check | Rewrite to `postgresql+psycopg2://`. |
| R3 | **CLI defect: config/driver/URL errors print a raw traceback and exit 1.** Those errors are raised when `db.database` is imported, but the CLI only catches `RuntimeError` there. Exit 1 is documented as "bad input file", so the code is misleading, and a traceback is not an operator-grade message. I checked the three failure messages above and none echoed the password, but a traceback is not a guarantee for other failures. | ran the CLI with a fake URL | **Fixed** in the hardening milestone (sanitized one-line diagnostic, exit 4). Section 2.4's self-test remains a cheap first check. |
| R4 | **`.env` auto-load can point the CLI at the wrong database** if `backend/.env` exists and you forgot to export the variable. | `core/config.py` | Always `export DATABASE_URL=…` explicitly and run the identity check (2.5) before any write. |
| R5 | **Sequence drift.** Rows loaded with explicit ids (the question bank was populated outside this codebase) leave `question_bank_id_seq` behind `max(id)`; the first insert then fails with `duplicate key value violates unique constraint "question_bank_pkey"` → CLI exit 4. | PostgreSQL behaviour; the repo never creates the rows itself | Check in 4.3; fix only with a reviewed `setval` (section 7, step 7). |
| R6 | **Missing `topic` column ⇒ importer fails** (exit 4, `UndefinedColumn`), because `create_all` never alters existing tables. | `create_all` semantics | Run 0005 first; verify in 4.2. |
| R7 | **psql is not transactional by default**; the three 0006 `UPDATE`s would commit independently. | psql default autocommit | Always `-v ON_ERROR_STOP=1 --single-transaction`. |
| R8 | **Locks.** `ADD COLUMN` (nullable, no default) is metadata-only but needs a brief `ACCESS EXCLUSIVE` lock; `CREATE INDEX` (non-concurrent) blocks writes on `question_bank` while it builds. It queues behind any long-running transaction, and everything else then queues behind it. | PostgreSQL behaviour | Set `lock_timeout` (2.2) so it fails fast instead of stalling the app. |
| R9 | **Backfill keyword false positives.** `ILIKE '%sql%'` also matches *MySQL, NoSQL, PostgreSQL, SQLite*; `%python%` matches *Pythonic*. The rule is identical to the application's `resolve_conservative_topic()` (substring, same precedence), so this is documented behaviour, not a bug — but a "NoSQL" question would be labelled `SQL`. | file + `weakness_classifier.py` | Review query 4.5(c) before running 0006; skip 0006 if the list is unacceptable (NULL is a valid permanent state). |
| R10 | **No undo record for 0006.** It does not store which rows were NULL before. | file | Save the pre-image to a local CSV (5.2) and take the backup. |
| R11 | **Privileges.** Migrations need table-owner rights; the CLI's role needs `INSERT`/`SELECT` on `question_bank` and `USAGE` on `question_bank_id_seq`. Managed hosts often give the app role no DDL rights. | PostgreSQL permissions | Check in 2.5/4.2; run migrations with the owner role and the CLI with the app role, and rehearse exactly that split on staging. |
| R12 | **Duplicate detection is exact and case-sensitive** on `(role, difficulty, question_text)`. Existing rows that differ only in case/whitespace are not seen as duplicates, and rows with out-of-vocabulary difficulty values (`Easy`, `EASY`) can't be matched or authored. | `find_duplicate()` | Profile data in 4.4 before importing. |
| R13 | **Concurrency.** No unique constraint (deliberate) + READ COMMITTED: two simultaneous importers can both insert the same question. | design | One operator; pause other writers. |
| R14 | **Encoding.** PostgreSQL text cannot contain NUL (`\u0000`); a non-UTF8 database encoding can reject some characters. Either surfaces as a database error → exit 4, rolled back. | PostgreSQL behaviour | Check `server_encoding` in 2.5. |
| R15 | **`pg_dump` older than the server refuses to run.** | PostgreSQL behaviour | Compare versions in 2.5. |
| R16 | **Copying production user data to staging** (users, hashed passwords, resumes) is a privacy exposure. | schema | Staging restore uses schema-only plus `question_bank` data only (3.4). |

**Status after the PostgreSQL Compatibility and CLI Error Hardening milestone:** R1 is addressed by pinning `sqlalchemy==2.0.55` and `psycopg2-binary==2.9.10` in `requirements.txt` (plain `postgresql://` also works again under 2.0.x, but use the explicit `+psycopg2` form anyway) and R2/R3 are fixed in the CLI: bad scheme, unparsable URL, missing driver or missing configuration now print one sanitized line and exit **4** (not a traceback with exit 1). R6 is now a clear preflight message (`missing required column(s): topic … does not run migrations`) that stops before any write, including `create_all`. R4, R5, R7–R16 remain operator responsibilities and are unchanged.

---

## 2. Prerequisites and one-time setup

### 2.1 Tools on the machine you run from
`psql`, `pg_dump`, `pg_restore`, `createdb`/`dropdb` (all same major version as the server or newer), and a backend virtualenv created from the pinned `backend/requirements.txt` (SQLAlchemy 2.0.55, psycopg2-binary 2.9.10).

```bash
psql --version; pg_dump --version                      # [R]
cd backend && python -c "import psycopg2, sqlalchemy; print(sqlalchemy.__version__)"   # [R] must not raise
```

### 2.2 Shell hygiene (do this in every terminal you use)
```bash
set +o history                       # keep credentials out of shell history
unset DATABASE_URL PG_URI            # start clean; no stale target
export PGOPTIONS='-c lock_timeout=5s -c statement_timeout=120s'   # fail fast instead of stalling the app
export PGCONNECT_TIMEOUT=10
```
Never use `set -x`, and never `echo "$DATABASE_URL"`.

### 2.3 Two URL forms (psql cannot read the `+psycopg2` form)
```bash
# Fill in privately; ?sslmode=require is typical for managed services.
export PG_URI='postgresql://USER:PASSWORD@HOST:5432/DBNAME?sslmode=require'          # for psql / pg_dump / pg_restore
export DATABASE_URL="${PG_URI/postgresql:\/\//postgresql+psycopg2:\/\/}"            # for the app and the CLI
```
Set these to the **STAGING** database first. Production values are set only in section 6.

### 2.4 App-side connectivity self-test **[R]** (avoids R1–R3 surprises)
```bash
cd backend
python - <<'PY'
import sqlalchemy as sa, os
e = sa.create_engine(os.environ["DATABASE_URL"])
with e.connect() as c:
    print(c.execute(sa.text("select 1")).scalar())
PY
```
Expected: `1`. A traceback here means a URL/driver problem (R1/R2); fix it before continuing.

### 2.5 Identity and capability check **[R]** — run before every session
```bash
psql "$PG_URI" -X -At <<'SQL'
select 'db='||current_database()||' user='||current_user||' server_addr='||coalesce(inet_server_addr()::text,'local');
select 'version='||current_setting('server_version');
select 'encoding='||current_setting('server_encoding');
select 'owner_of_question_bank='||tableowner from pg_tables where tablename='question_bank';
select 'is_owner='||(tableowner=current_user) from pg_tables where tablename='question_bank';
SQL
```
Expected: the database name and host you **intend** (`server_addr` prints with a mask such as `127.0.0.1/32`). If `db=` or `server_addr` is not what you expected, stop (R4). `encoding=UTF8`. `pg_dump --version` major ≥ `server_version` major (R15). If you plan to run migrations with this role, `is_owner=true` (R11).

### 2.6 Read-only guard for read-only phases
Libpq honours `PGOPTIONS`; adding `default_transaction_read_only=on` makes the **server itself** reject writes from `psql` *and* from the CLI's dry-run. Prove it works on staging before relying on it. Two checks, in this order:

**(a) Zero-write check [R]** — just reports the setting; cannot change anything:
```bash
PGOPTIONS='-c default_transaction_read_only=on' psql "$PG_URI" -X -At -c "show default_transaction_read_only" -c "show transaction_read_only"
```
Expected: `on` and `on`. Anything else: the option did not reach the server; do not rely on the guard.

**(b) Behavioural probe [R if the guard works; otherwise a rolled-back write to a temporary object]** — attempts a write inside a transaction that is always rolled back, on a *temporary* table, so no persistent object can exist whether or not the guard works (a temp table is dropped by `ROLLBACK` and, in any case, when the session ends):
```bash
PGOPTIONS='-c default_transaction_read_only=on' psql "$PG_URI" -X -At <<'SQL'
begin;
create temp table ro_probe(i int);
rollback;
SQL
```
Expected with a working guard: `BEGIN`, `ERROR:  cannot execute CREATE TABLE in a read-only transaction`, `ROLLBACK`. If instead you see `CREATE TABLE`, the guard is **not** working: nothing persists (the temp table is rolled back — confirm with `select count(*) from pg_class where relname='ro_probe'` → `0`), but **stop and do not rely on the guard**.

*Why this replaced the earlier probe:* the earlier `create table ro_probe(i int)` was labelled read-only, but if the guard silently failed it would have created a real, persistent table (verified in the Appendix A rehearsal: it did, `persisted: ro_probe`). Never use a non-temporary, non-rolled-back write as a "read-only" test.

---

## 3. Backup — mandatory gate

### 3.1 Full logical backup **[W-local]**
```bash
mkdir -p ~/pg_runbook && cd ~/pg_runbook
TS=$(date +%Y%m%d_%H%M%S)
pg_dump "$PG_URI" -Fc -Z 6 --no-owner -f "backup_${TS}.dump"
ls -l "backup_${TS}.dump"
```
Expected: a non-empty file, no error output. (If the database is a managed service, **also** take a provider snapshot/point-in-time marker and record its id; a dump alone does not capture roles or extensions.)

### 3.2 Verify the archive is readable **[R]**
```bash
pg_restore --list "backup_${TS}.dump" | grep -E "TABLE (public )?(question_bank|users|interview_sessions)"
sha256sum "backup_${TS}.dump" > "backup_${TS}.dump.sha256"
```
Expected: the three tables listed. Keep the checksum with the file; store the file somewhere other than the database host.

### 3.3 Prove it restores (this is the "verified" part) **[W-schema]** on a *scratch* database only
```bash
createdb --maintenance-db="postgresql://USER:PASSWORD@HOST:5432/postgres?sslmode=require" runbook_restore_check
pg_restore -d "postgresql://USER:PASSWORD@HOST:5432/runbook_restore_check?sslmode=require" --no-owner "backup_${TS}.dump"
psql "postgresql://USER:PASSWORD@HOST:5432/runbook_restore_check?sslmode=require" -X -At -c "select count(*) from question_bank"
```
Expected: the count equals `select count(*) from question_bank` on the source (compare with 4.1). Then `dropdb runbook_restore_check`. If your host doesn't permit `createdb`, restore into a local disposable PostgreSQL instead.

### 3.4 Build the **staging** database **[W-schema]/[W-data]** (never from production user data)
Preferred, privacy-safe: schema of everything + data of `question_bank` only.
```bash
pg_dump "$PROD_PG_URI" -s --no-owner -f staging_schema.sql                 # [R] on prod, writes local file
pg_dump "$PROD_PG_URI" -a -t question_bank --no-owner -f staging_qb_data.sql
createdb ... runbook_staging
psql "$STAGING_PG_URI" -X -v ON_ERROR_STOP=1 --single-transaction -f staging_schema.sql
psql "$STAGING_PG_URI" -X -v ON_ERROR_STOP=1 --single-transaction -f staging_qb_data.sql
```
`PROD_PG_URI` is used here **read-only for dumps only**; section 2.6's read-only guard is recommended on those two `pg_dump` lines (`PGOPTIONS=…` prefix). Rebuild this staging database from scratch if any rehearsal step leaves it in a state you don't understand.

---

## 4. Read-only inspection (staging first, then production in section 6)

All queries are **[R]**. Prefix with `PGOPTIONS='-c default_transaction_read_only=on'` if you want server-enforced read-only.

### 4.1 Row counts and a reference checksum
```sql
select count(*) as total, max(id) as max_id from question_bank;
select md5(string_agg(id||'|'||coalesce(role,'')||'|'||coalesce(difficulty,'')||'|'||question_text||'|'||coalesce(expected_keywords,''), E'\n' order by id)) as content_md5
from question_bank;
```
Record `total`, `max_id`, `content_md5` ("BEFORE"). The checksum deliberately excludes `topic` so it stays valid across 0005/0006 and proves the importer never changed existing rows.

### 4.2 Which migrations are already applied (there is no migrations table)
```sql
select 'M0001 interview_questions.is_followup' as item, exists(select 1 from information_schema.columns where table_name='interview_questions' and column_name='is_followup') as present
union all select 'M0002 interview_transition_events', to_regclass('public.interview_transition_events') is not null
union all select 'M0003 answer_evaluations', to_regclass('public.answer_evaluations') is not null
union all select 'M0003 evaluation_evidence_items', to_regclass('public.evaluation_evidence_items') is not null
union all select 'M0004 weakness_signals', to_regclass('public.weakness_signals') is not null
union all select 'M0005 question_bank.topic', exists(select 1 from information_schema.columns where table_name='question_bank' and column_name='topic')
union all select 'M0005 ix_question_bank_topic', to_regclass('public.ix_question_bank_topic') is not null;
```
Expected: `M0005` rows are `false` if 0005 has never run. If any of 0001–0004 are `false`, **stop**: those predate this runbook and the Phase 3+ code needs them. (Note: `create_all` in the app may have created the new *tables* itself; a missing *column* like `is_followup` or `topic` is never auto-added.)

### 4.3 Sequence health (R5)
```sql
select pg_get_serial_sequence('question_bank','id') as seq;
select last_value, is_called from question_bank_id_seq;   -- use the name returned above
select max(id) from question_bank;
```
Expected: `last_value >= max(id)` (or `is_called = f` with `last_value > max(id)`; e.g. a fresh sequence reads `1 | f`, which is only healthy when the table has no row with id ≥ 1). If `last_value < max(id)` the importer will fail with a duplicate-key error; this needs the reviewed `setval` fix (section 7, step 7) **before** `--apply`.

### 4.4 Data profile (R12)
```sql
-- (a) difficulty vocabulary; importer accepts only easy/medium/hard (exact, lowercase)
select difficulty, count(*) from question_bank group by 1 order by 2 desc;
-- (b) role spellings; case variants are NOT treated as duplicates
select role, count(*) from question_bank group by 1 order by 1;
select lower(trim(role)) r, array_agg(distinct role) variants from question_bank group by 1 having count(distinct role)>1;
-- (c) exact duplicates the importer would call duplicates (same role, difficulty, text)
select role, difficulty, question_text, count(*), array_agg(id order by id) from question_bank group by 1,2,3 having count(*)>1;
-- (d) near-duplicates the importer would NOT detect
select lower(trim(question_text)) t, count(*), array_agg(id order by id) from question_bank group by 1 having count(*)>1;
-- (e) bad rows
select id from question_bank where question_text is null or btrim(question_text)='';
select id, expected_keywords from question_bank where expected_keywords is not null and btrim(replace(expected_keywords,',',''))='';
-- (f) topic distribution (before 0005 this query errors: that's expected)
select topic, count(*) from question_bank group by 1 order by 1 nulls first;
```
Existing duplicates are **never auto-deleted**; this is information for you. Out-of-vocabulary difficulties mean those rows cannot be reproduced by the importer; decide separately whether to normalise them (not part of this runbook).

### 4.5 Backfill preview (R9) — the commented dry-run from 0006, extended
```sql
-- (a) what each row would receive (same precedence as the UPDATEs: python, sql, machine learning)
select id, difficulty, left(question_text,100) as question,
       case when question_text ilike '%python%' then 'Python'
            when question_text ilike '%sql%' then 'SQL'
            when question_text ilike '%machine learning%' then 'Machine Learning' end as would_be_topic
from question_bank where topic is null order by id;
-- (b) summary
select case when question_text ilike '%python%' then 'Python'
            when question_text ilike '%sql%' then 'SQL'
            when question_text ilike '%machine learning%' then 'Machine Learning' end as would_be_topic, count(*)
from question_bank where topic is null group by 1 order by 1 nulls first;
-- (c) review list: likely false positives and ambiguous rows
select id, question_text from question_bank
where topic is null and (
      (question_text ilike '%sql%' and question_text !~* '\ysql\y')                  -- MySQL / NoSQL / PostgreSQL / SQLite
   or (question_text ilike '%python%' and question_text !~* '\ypython\y')            -- Pythonic
   or ((question_text ilike '%python%')::int + (question_text ilike '%sql%')::int + (question_text ilike '%machine learning%')::int > 1))  -- multiple keywords: first wins
order by id;
```
**Run 4.5 on a database where `topic` exists** (after 0005); before that, drop `where topic is null`/`topic` references. Decide: accept the list as is, or skip 0006 entirely. `NULL` is a valid permanent state and the safest default.

---

## 5. Phase 3 migration and backfill rehearsal (STAGING ONLY)

### 5.1 Apply 0005 **[W-schema]**
```bash
cd <repo root>
psql "$PG_URI" -X -v ON_ERROR_STOP=1 --single-transaction -f backend/db/migrations/0005_question_bank_topic.sql
```
Expected output: `ALTER TABLE` then `CREATE INDEX`. Re-run it once: expected `NOTICE: column "topic" … already exists, skipping` and `NOTICE: relation "ix_question_bank_topic" already exists, skipping` (idempotent).
Verify (4.2): both `M0005` rows `true`; (4.1) `total`, `max_id`, `content_md5` unchanged; 4.4(f): every row `topic IS NULL` (all NULL).

### 5.2 Save the pre-image for 0006 **[W-local]**
```bash
psql "$PG_URI" -X -c "\copy (select id, topic from question_bank order by id) to 'qb_topics_before_${TS}.csv' csv header"
```

### 5.3 Rehearse 0006 inside a transaction that is rolled back **[W-data → rolled back]**
```bash
psql "$PG_URI" -X -v ON_ERROR_STOP=1 <<'SQL'
begin;
\i backend/db/migrations/0006_question_bank_topic_backfill.sql
select topic, count(*) from question_bank group by 1 order by 1 nulls first;
rollback;
SQL
psql "$PG_URI" -X -At -c "select count(*) filter (where topic is not null) from question_bank"
```
Expected: `UPDATE a`, `UPDATE b`, `UPDATE c` (counts), then a topic distribution whose counts match 4.5(b); after the `rollback`, the final query prints `0` (nothing persisted). Note `a` counts rows containing "python"; `b` counts rows containing "sql" **not** already labelled Python; `c` likewise for machine learning.

### 5.4 Apply 0006 for real **[W-data]** (only if 4.5 review was accepted)
```bash
psql "$PG_URI" -X -v ON_ERROR_STOP=1 --single-transaction -f backend/db/migrations/0006_question_bank_topic_backfill.sql
```
Verify: topic distribution equals 4.5(b); `total`, `max_id`, `content_md5` unchanged; re-running prints `UPDATE 0` three times (idempotent).

---

## 6. Phase 5 importer rehearsal (STAGING ONLY), with synthetic data

Fixtures use role `runbook-test` and a `[RUNBOOK]` prefix so they cannot be mistaken for, or selected as, real interview content. **Do not use `scripts/sample_questions.json` here**: it contains realistic questions for the real role `backend` that could collide with real data.

```bash
mkdir -p ~/pg_runbook && cd ~/pg_runbook
cat > valid.json <<'EOF'
[
 {"question_text":"[RUNBOOK] What is a Python list comprehension?","role":"runbook-test","difficulty":"easy","expected_keywords":"list,comprehension,loop","topic":"Python"},
 {"question_text":"[RUNBOOK] What does a SQL GROUP BY do?","role":"runbook-test","difficulty":"medium","expected_keywords":"group,aggregate","topic":"SQL"},
 {"question_text":"[RUNBOOK] Why does a model overfit?","role":"runbook-test","difficulty":"hard","topic":"Machine Learning"},
 {"question_text":"[RUNBOOK] Question with no topic","role":"runbook-test","difficulty":"easy"}
]
EOF
cat > invalid.json <<'EOF'
[
 {"question_text":"[RUNBOOK] fine","role":"runbook-test","difficulty":"easy"},
 {"question_text":"[RUNBOOK] bad difficulty","role":"runbook-test","difficulty":"expert"},
 {"question_text":"[RUNBOOK] bad topic","role":"runbook-test","difficulty":"easy","topic":"General"}
]
EOF
cat > dup.json <<'EOF'
[
 {"question_text":"[RUNBOOK] What is a Python list comprehension?","role":"runbook-test","difficulty":"easy","expected_keywords":"CHANGED"},
 {"question_text":"[RUNBOOK] New one","role":"runbook-test","difficulty":"easy"},
 {"question_text":"[RUNBOOK] New one","role":"runbook-test","difficulty":"easy","expected_keywords":"second-copy"}
]
EOF
```
All commands below run from `backend/` with staging `DATABASE_URL` exported (2.3). Before step I1, re-record 4.1 ("BEFORE") and take the 3.1 backup of the staging DB too if it holds anything you care about.

| step | command | tag | expected exit | expected output / database effect |
|---|---|---|---|---|
| I0 | `python -m scripts.import_questions_cli --help` | no DB | 0 | usage text incl. `--apply` |
| I1 | `PGOPTIONS='-c default_transaction_read_only=on -c lock_timeout=5s' python -m scripts.import_questions_cli ~/pg_runbook/valid.json` | **[R]** | 0 | `Mode: DRY-RUN (no database changes)`, `Would create: 4`, `Skipped duplicates … : 0`, both invalid counts 0. Rows unchanged (4.1). If you get exit 4, read the class name: a message `table 'question_bank' is missing required column(s): topic` ⇒ run migration 0005 yourself (the CLI never does, and it stops before `create_all`); `ProgrammingError, SQLSTATE 42501` ⇒ privileges (R11); `OperationalError` ⇒ connectivity |
| I2 | `… import_questions_cli ~/pg_runbook/invalid.json --apply` | exits before any DB access | 3 | `Mode: APPLY (aborted before any database access)`, `Invalid (validation errors): 2`, lines `VALIDATION ERROR` for items 2 and 3, `Duplicates were not evaluated…`. **Check no change:** 4.1 identical, and (on a database missing tables) no tables created |
| I3 | `… import_questions_cli ~/pg_runbook/valid.json --apply` | **[W-schema]** (idempotent `create_all`) + **[W-data]** | 0 | `Mode: APPLY`, `Created: 4`, other counts 0 |
| I4 | verify (below) | **[R]** | – | 4 new rows, nothing else changed |
| I5 | `… import_questions_cli ~/pg_runbook/valid.json --apply` (again) | **[W]** no-op | 0 | `Created: 0`, `Skipped duplicates … : 4`, each `SKIPPED DUPLICATE (existing row id=N); not modified` |
| I6 | `… import_questions_cli ~/pg_runbook/dup.json --apply` | **[W-data]** | 0 | `Created: 1`, `Skipped duplicates: 2`: item 1 → existing row (its keywords stay as before, **not** `CHANGED`); item 3 → `identical earlier item in this file` |
| I7 | privileges split (only if the migration role differs from the app role) | – | – | run I1/I3 with the **app** role. Without grants: exit 4, `ProgrammingError, SQLSTATE 42501`. Grants needed (run as the owner): `grant select, insert on question_bank to <app_role>; grant usage on sequence question_bank_id_seq to <app_role>;` then it succeeds |
| I8 | failure/rollback probe: `PGOPTIONS='-c default_transaction_read_only=on' … valid.json --apply` | write attempt rejected by the server | 4 | `ERROR: database failure (InternalError, SQLSTATE 25006); transaction rolled back, nothing was committed.` (the CLI prints only the SQLAlchemy class name and the SQLSTATE; the server message is `read-only transaction`) Row count unchanged. This exercises the real PostgreSQL rollback path |

Verification after I3/I6 **[R]**:
```sql
select id, role, difficulty, topic, left(question_text,50) from question_bank where role='runbook-test' order by id;
select count(*) from question_bank;                       -- BEFORE total + 4 (+1 after I6)
select md5(string_agg(id||'|'||coalesce(role,'')||'|'||coalesce(difficulty,'')||'|'||question_text||'|'||coalesce(expected_keywords,''), E'\n' order by id))
from question_bank where id <= :BEFORE_MAX_ID;            -- must equal BEFORE content_md5 (existing rows untouched)
select pg_get_serial_sequence('question_bank','id');       -- ids of new rows are > BEFORE_MAX_ID and increasing in file order
```
Also confirm the application still works on staging: start the app against the staging DB and start one interview for each real role (read-only to question_bank).

**Staging cleanup (staging only):** `delete from question_bank where role='runbook-test';` inside a transaction after reviewing `select … where role='runbook-test'`.

### Go / no-go gates for production
All must hold: sections 3.1–3.3 done for the **production** database; every 5.x and I0–I8 result matched the "expected" column; 4.2 for production shows what you expect; 4.3 sequence healthy (or fix reviewed); 4.4 and 4.5(c) reviewed and accepted; migration/CLI role privileges verified; a maintenance window agreed; rollback owner named.

---

## 7. Production procedure (only after the gates)

1. Set `PG_URI`/`DATABASE_URL` to production; run **2.5** and confirm host/db/user.
2. Backup (3.1–3.3) — fresh, taken inside the window.
3. Inspect (4.1–4.5, read-only).
4. **0005** (5.1) if 4.2 says it's missing. Deploy Phase 3+ application code only after this (code that reads `QuestionBank.topic` fails on a missing column; if Phase 3+ code is already running, the column must already exist — 4.2 will tell you).
5. Pre-image (5.2), then **0006** (5.4) only if you decided to run it.
6. **Do not import real questions until you have your reviewed question file.** When you do: validate with the dry-run (I1-style, read-only guard on), review the output, then `--apply`. Record `BEFORE` values (4.1) and verify after as in section 6.
7. Sequence fix, only if 4.3 flagged drift: `select setval('question_bank_id_seq', (select max(id) from question_bank));` **[W]** — run inside a transaction, after backup, and confirm `last_value = max(id)`.


---

## 8. Rollback and recovery

| situation | action | risk |
|---|---|---|
| 0005 applied, want it undone | `drop index if exists ix_question_bank_topic; alter table question_bank drop column if exists topic;` **only together with reverting the application code** (the ORM selects `topic`) | Loses any topics assigned since. |
| 0006 applied, want it undone | Using the saved CSV: load into a temp table and `update question_bank q set topic = b.topic from before b where q.id = b.id and q.topic is distinct from b.topic;` (rows that were NULL return to NULL) — inside a transaction, after previewing the row count | Only exact if no one assigned topics in between. Otherwise restore the backup. |
| Importer failed (exit 4) | Nothing was committed (single commit). Verify with 4.1 that counts are unchanged; fix the cause (R1/R5/R6/R11) and rerun | none |
| Importer succeeded but content is wrong | Identify the new rows: `select * from question_bank where id > :BEFORE_MAX_ID order by id;` If **only** the importer wrote since then, review the list and delete exactly those ids in a transaction; otherwise restore. There is intentionally no `--delete`/`--update` feature. | Interview sessions copy question text, so deleting bank rows doesn't break existing sessions (no foreign key points at `question_bank`), but verify nothing live selected them. |
| Anything unexpected / data loss suspected | Stop writers; restore the verified dump into a **new** database (`createdb` + `pg_restore --no-owner`), validate with 4.1, then switch `DATABASE_URL`; do not restore over the live database blindly | Loses all writes (new interviews, users) since the backup — hence the maintenance window. |

---

## 9. Open items (updated)

1. ~~CLI hardening (R3) and `topic` preflight (R6)~~ — **done** in the PostgreSQL Compatibility and CLI Error Hardening milestone (see 1.3 status note).
2. ~~Pin `sqlalchemy` / `psycopg2-binary` (R1)~~ — **done**: `sqlalchemy==2.0.55`, `psycopg2-binary==2.9.10`. Other dependencies (FastAPI, pydantic, etc.) remain unpinned; that was out of scope.
3. Still yours to decide: whether to normalise any out-of-vocabulary existing difficulty values or case-variant roles found in 4.4 (not part of this runbook; the rehearsal data deliberately contained both to show the queries catch them).

## 10. What was and wasn't verified

* **Verified in a sandbox rehearsal (Appendix A), PostgreSQL 16.15, synthetic data, throwaway cluster:** sections 2.5, 2.6, 4.1–4.5, 5.1–5.4, 6 steps I0–I8 and the sequence-drift, privilege, `lock_timeout` and wrong-password behaviours, with the CLI at the hardened version.
* **Not verified (still yours):** anything on your real server: its PostgreSQL version, hosting/provider restrictions, role and privilege layout, SSL requirements, real data shape, extensions, connection poolers (e.g. PgBouncer in transaction mode and `PGOPTIONS` session settings), `pg_dump`/`pg_restore` mechanics (the backup/restore steps in section 3 were **not** rehearsed), and managed-service snapshots.

---

## Appendix A — Sandbox rehearsal record

Environment: PostgreSQL **16.15** (Ubuntu package), a throwaway cluster in a temporary directory, loopback only, password auth (`scram-sha-256`), destroyed afterwards; Python 3.13, SQLAlchemy 2.0.55, psycopg2-binary 2.9.10; synthetic rows only. Roles: an owner role and a limited "app" role. The database was first put into a **pre-0005 state** (all tables created, then `question_bank.topic` and its index dropped) and filled with 12 synthetic rows with explicit ids 1–12 (so the id sequence was *not* advanced), including `MySQL`/`NoSQL`/`Pythonic`/multi-keyword questions, duplicates, a `Backend` vs `backend` role variant and an `Easy` difficulty.

| runbook step | observed |
|---|---|
| 2.5 identity | `db=rehearsal user=… server_addr=127.0.0.1/32`, `version=16.15`, `encoding=UTF8`, `is_owner=true` |
| 2.6 old probe, guard on | `ERROR: cannot execute CREATE TABLE in a read-only transaction` |
| 2.6 old probe, guard off | `CREATE TABLE`; **`persisted: ro_probe`** (object left behind) — the reason for the fix |
| 2.6 `SHOW` | `on` / `on` |
| 2.6 new probe, guard on | `BEGIN`, `ERROR: cannot execute CREATE TABLE in a read-only transaction`, `ROLLBACK` |
| 2.6 new probe, guard off | `CREATE TABLE`, then `ROLLBACK`; remaining `ro_probe` objects: **0** |
| 4.2 | M0001–M0004 present; both M0005 rows `f` |
| 4.3 | `last_value=1, is_called=f` vs `max(id)=12` — drift present (as predicted) |
| 4.4 | difficulty `easy 8 / medium 2 / Easy 1 / hard 1`; role variants `{Backend,backend}`; exact-duplicate group `{8,11,12}`; near-duplicate group of 5; `4.4(f)` before 0005 → `column "topic" does not exist` |
| CLI before 0005 (dry-run and `--apply`) | exit 4, `missing required column(s): topic … does not run migrations. Nothing was changed.` |
| 5.1 | `ALTER TABLE`, `CREATE INDEX`; second run: `NOTICE … already exists, skipping` ×2; rows/ids unchanged; all topics NULL |
| 4.5 | (b) `NULL 5 / Machine Learning 1 / Python 3 / SQL 3`; (c) flagged ids 4 (MySQL), 6 (Pythonic), 7 (multi-keyword). Row 5 "Compare NoSQL and SQL stores" is **not** flagged because it also contains a standalone "SQL" |
| 5.3 | `UPDATE 3`, `UPDATE 3`, `UPDATE 1` (matches 4.5(b)); after `ROLLBACK`, 0 non-NULL topics |
| 5.4 | same counts; re-run `UPDATE 0` ×3; `content_md5` identical before and after |
| I1 (dry-run, read-only guard + lock_timeout) | exit 0, `Would create: 4`, no change |
| I2 (invalid, `--apply`) | exit 3, `Mode: APPLY (aborted before any database access)`, two `VALIDATION ERROR` lines |
| I3 (apply, drifted sequence) | exit 4, `IntegrityError, SQLSTATE 23505`, rows still 12 (rolled back) |
| 7.7 `setval` fix | `12`; `last_value=12, is_called=t`; apply then succeeded: `Created: 4` |
| I5 | `Skipped duplicates: 4`, each with its existing id, rows not modified |
| I6 | `Created: 1`, `Skipped: 2` (existing row `13` unchanged — keywords **not** `CHANGED`; and `identical earlier item in this file`) |
| I7 (app role, no grants) | exit 4, `ProgrammingError, SQLSTATE 42501`; after the two grants: dry-run and apply succeeded |
| I8 (read-only guard + `--apply`) | exit 4, `InternalError, SQLSTATE 25006`, row count unchanged |
| R8 lock timeout | `ALTER TABLE` behind an open transaction: `ERROR: canceling statement due to lock timeout`; column not added |
| wrong password via CLI | exit 4, `OperationalError` (no SQLSTATE: connection-level failure), password not printed |
| `postgres://` via CLI | exit 4, sanitized `scheme: postgres` message, no traceback |

The same behaviours are encoded as opt-in tests (`backend/tests/test_postgres_optin.py`, enabled with `PLACEMENTSUITE_TEST_POSTGRES_URL` pointing at a disposable database whose name starts with `test`, `scratch` or `rehearsal`).
