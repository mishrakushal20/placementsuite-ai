"""
Minimal Gemini client using only the standard library (no new dependency).

Calls the public Generative Language REST API:
    POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent

and returns parsed JSON (the request asks for application/json output).
Any failure (no key, network error, HTTP error, rate limit, bad JSON)
raises GeminiError so callers can fall back instead of crashing an
interview mid-session.
"""

import json
import time
import logging
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from core.config import GEMINI_API_KEY, GEMINI_MODEL, GEMINI_TIMEOUT_SECONDS

logger = logging.getLogger("placementsuite.gemini")

_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Transient server-side errors worth a quick retry. 429 (quota) is not
# retried: waiting a second will not clear a rate limit.
_RETRYABLE_STATUS = {500, 502, 503, 504}
_MAX_ATTEMPTS = 3


class GeminiError(Exception):
    """Any problem talking to Gemini or parsing its reply."""


def is_configured() -> bool:
    return bool(GEMINI_API_KEY)


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return text.strip()


def generate_json(
    prompt: str,
    *,
    system_instruction: Optional[str] = None,
    temperature: float = 0.2,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    key = api_key or GEMINI_API_KEY
    if not key:
        raise GeminiError("GEMINI_API_KEY is not set")

    model_name = model or GEMINI_MODEL

    generation_config: Dict[str, Any] = {
        "temperature": temperature,
        "responseMimeType": "application/json",
    }
    # 2.5-flash "thinks" by default, which adds seconds of latency that
    # a live interview does not need for short grading tasks.
    if model_name.startswith("gemini-2.5-flash"):
        generation_config["thinkingConfig"] = {"thinkingBudget": 0}

    body: Dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": generation_config,
    }
    if system_instruction:
        body["systemInstruction"] = {"parts": [{"text": system_instruction}]}

    request = urllib.request.Request(
        _ENDPOINT.format(model=model_name),
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )

    payload = None
    for attempt in range(_MAX_ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=timeout or GEMINI_TIMEOUT_SECONDS) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as e:
            if e.code in _RETRYABLE_STATUS and attempt < _MAX_ATTEMPTS - 1:
                logger.warning("Gemini HTTP %s, retrying (%d/%d)", e.code, attempt + 1, _MAX_ATTEMPTS - 1)
                time.sleep(1.5 * (attempt + 1))
                continue
            # Never log the key or full response body; status code is enough.
            raise GeminiError(f"Gemini HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise GeminiError(f"Gemini network error: {type(e).__name__}") from e
        except json.JSONDecodeError as e:
            raise GeminiError("Gemini returned a non-JSON HTTP body") from e

    if payload is None:
        raise GeminiError("Gemini returned no response")

    try:
        text = payload["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as e:
        raise GeminiError("Gemini reply had no text candidate") from e

    try:
        parsed = json.loads(_strip_fences(text))
    except json.JSONDecodeError as e:
        raise GeminiError("Gemini text was not valid JSON") from e

    if not isinstance(parsed, dict):
        raise GeminiError("Gemini JSON was not an object")
    return parsed