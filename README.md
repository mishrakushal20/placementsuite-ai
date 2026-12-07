# PlacementSuite AI

An adaptive mock-interview platform. You pick a role, answer five questions (typed or spoken), and get
instant feedback from an LLM grader, probing follow-ups, a per-session report and a roadmap built from your weak topics.

**Stack:** React 19 · FastAPI · PostgreSQL · SQLAlchemy · JWT auth · Google Gemini · pytest (200+ tests)

> Add a screenshot or a 2-minute demo GIF here before you share the repo. It is the single most effective thing you can do for it.

## What it does

| | |
|---|---|
| **LLM grading** | Gemini scores each answer on correctness, depth, completeness, communication and more, lists concepts covered and missed, and shows a model answer. |
| **Adaptive difficulty** | An evidence-based policy raises or lowers difficulty from your recent scores. |
| **Follow-ups** | A weak answer triggers a follow-up question on the same topic. |
| **Weakness tracking** | Low-scoring topics are logged and turned into a checkable roadmap. |
| **Resume-aware** | Upload a PDF and the first question is drawn from your resume. |
| **Voice mode** | Questions are read aloud and answers can be dictated (browser Web Speech API). |
| **Graceful fallback** | If Gemini is unavailable (no key, rate limit, timeout) grading falls back to the original keyword + embedding evaluator, so an interview never breaks mid-session. |

## Architecture

```mermaid
flowchart LR
  UI[React SPA] -->|JWT, JSON| API[FastAPI routes]
  API --> ENG[InterviewEngine<br/>state transitions + guards]
  ENG --> DIFF[DifficultyPolicy]
  ENG --> SEL[QuestionSelectionPolicy]
  ENG --> EVAL{{EvaluationStrategy}}
  EVAL --> GEM[GeminiEvaluationStrategy]
  EVAL -.fallback.-> LEG[LegacyEvaluationStrategy<br/>keywords + MiniLM]
  ENG --> WEAK[WeaknessClassifier]
  ENG --> DB[(PostgreSQL)]
```

Key design choices worth talking about in an interview:

- **One engine owns every state transition.** Routes are thin; the engine enforces ownership, atomic answer claiming
  (no double-submits) and valid transitions.
- **Evaluation is a strategy interface.** Adding Gemini meant adding one class and one fallback wrapper, with no change to the engine, policies or API contract.
- **Honest scoring metadata.** Dimensions a single answer cannot support (like consistency) are marked `deferred` rather than invented.
- **Prompt-injection aware.** The candidate's answer is sent to the LLM as delimited, untrusted data, and the model's JSON is validated and clamped before use.
- **Security basics done properly:** no secrets in the repo, bcrypt hashing, per-user authorization on every session route, CORS allow-list.

## Run it locally

### 1. Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-lite.txt                    # or requirements.txt for the embedding fallback too
cp .env.example .env
```

Edit `.env`:

- `DATABASE_URL`: Postgres URL, or `sqlite:///./dev_local.db` for a zero-setup start
- `JWT_SECRET_KEY`: run `python -c "import secrets; print(secrets.token_hex(32))"`
- `GEMINI_API_KEY`: free key from <https://aistudio.google.com/apikey> (optional; leave empty to use the built-in evaluator)

```bash
uvicorn main:app --reload                               # tables are created on startup
python -m scripts.import_questions_cli scripts/seed_questions.json            # dry run
python -m scripts.import_questions_cli scripts/seed_questions.json --apply    # load 65 questions
```

### 2. Frontend

```bash
cd frontend
npm install
cp .env.example .env        # REACT_APP_API_BASE_URL=http://127.0.0.1:8000
npm start
```

Open <http://localhost:3000>, create an account, and start an interview.

### Or with Docker

```bash
cp backend/.env.example backend/.env      # set JWT_SECRET_KEY and GEMINI_API_KEY
docker compose up --build
docker compose exec api python -m scripts.import_questions_cli scripts/seed_questions.json --apply
```

## Tests

```bash
cd backend
pip install -r requirements.txt
pytest -q
```

The Gemini tests mock the HTTP layer, so they need no key or network.

## Deploy (free tier)

1. **Database + API on Render:** New → Blueprint → select this repo (`render.yaml`). After the first deploy, set
   `GEMINI_API_KEY` and `ALLOWED_ORIGINS` (your frontend URL). Then, in the Render shell for the API service, run
   `python -m scripts.import_questions_cli scripts/seed_questions.json --apply`.
2. **Frontend on Vercel:** import the repo, set the root directory to `frontend`, add
   `REACT_APP_API_BASE_URL=https://<your-render-service>.onrender.com`.
3. Put the live URL and a demo GIF at the top of this README.

Free Render services sleep when idle, so the first request after a pause takes about 30 seconds.

## API at a glance

| Method | Path | Purpose |
|---|---|---|
| POST | `/register`, `/login` | Create account, get a JWT |
| GET | `/profile` | Current user |
| POST | `/resume/upload` | Upload a PDF resume |
| POST | `/interview/start` | Begin a session (`role`, `company`, `difficulty`) |
| POST | `/interview/answer` | Submit an answer, get score, feedback and the next step |
| GET | `/interview/sessions` | History for the dashboard |
| GET | `/interview/session/{id}` | Question-by-question review |
| GET | `/interview/complete?session_id=` | Final summary |
| GET | `/roadmap`, `/report` | Weak-topic plan and cross-session stats |

## Known limitations

- Access tokens expire after 30 minutes with no refresh flow; the UI sends you back to log in.
- Session history shows each answer and score, but the LLM's written feedback is shown live and not stored for later review.
- Voice input relies on the browser's Web Speech API (Chrome and Edge).
- The question bank is a 65-question seed across four tracks. Extend `backend/scripts/seed_questions.json` and re-import.
- The `docs/` folder holds the original phase-by-phase design notes, including plans for features that are intentionally out of scope for this version.
