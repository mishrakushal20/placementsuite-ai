"""
Centralized application configuration.

Phase 0 requirement: no secrets in source code. Everything here is read
from environment variables (optionally loaded from a local .env file via
python-dotenv, which is itself git-ignored). The application fails fast
at startup if a required secret is missing, rather than silently falling
back to an insecure default.
"""

import os
import sys

from dotenv import load_dotenv

# Load a local .env file if present (no-op in real deployments where env
# vars are injected by the platform/secret manager instead).
load_dotenv()


def _require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        sys.stderr.write(
            f"\n[CONFIG ERROR] Required environment variable '{name}' is not set.\n"
            f"Copy backend/.env.example to backend/.env and fill in real values,\n"
            f"or set '{name}' in your deployment environment.\n\n"
        )
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


DATABASE_URL: str = _require("DATABASE_URL")

JWT_SECRET_KEY: str = _require("JWT_SECRET_KEY")
JWT_ALGORITHM: str = os.environ.get("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES: int = int(os.environ.get("JWT_EXPIRE_MINUTES", "30"))

# Comma-separated list, e.g. "http://localhost:3000,https://app.example.com"
_raw_origins = os.environ.get("ALLOWED_ORIGINS", "")
ALLOWED_ORIGINS: list[str] = [o.strip() for o in _raw_origins.split(",") if o.strip()]

# Feature flag introduced in Phase 1: weak-topic-based routing is disabled
# so interview behavior is deterministic while the state machine is
# stabilized. Re-enable only via explicit, tested policy work (Phase 2+).
ENABLE_WEAK_TOPIC_ROUTING: bool = os.environ.get(
    "ENABLE_WEAK_TOPIC_ROUTING", "false"
).lower() in ("1", "true", "yes")

# Feature flag introduced in Question Engine Phase 2: when enabled,
# InterviewEngine's deterministic QuestionSelectionPolicy path is given
# an optional preferred_topic derived from evidence-backed weakness
# signals (see InterviewEngine._sufficiently_weak_topics). This is a
# PREFERENCE only — the policy still falls back to ordinary
# deterministic selection whenever no eligible preferred-topic
# candidate exists, and selection never fails because of it. Disabled
# by default so Phase 1's purely deterministic, topic-unaware behavior
# remains the default until explicitly turned on. See
# docs/QUESTION_ENGINE.md, "Opt-in weakness-aware selection (Phase 2)".
ENABLE_WEAKNESS_AWARE_SELECTION: bool = os.environ.get(
    "ENABLE_WEAKNESS_AWARE_SELECTION", "false"
).lower() in ("1", "true", "yes")


# ---------------------------------------------------------------------------
# Gemini (optional). With no key set, the app silently uses the original
# keyword/embedding evaluator, so local dev and the test suite need no
# network or account. Get a free key at https://aistudio.google.com/apikey
# ---------------------------------------------------------------------------
GEMINI_API_KEY: str = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL: str = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()
GEMINI_TIMEOUT_SECONDS: float = float(os.environ.get("GEMINI_TIMEOUT_SECONDS", "25"))
