"""
Semantic similarity for the legacy (non-LLM) evaluator.

The embedding model is loaded lazily on first use, so the API boots fast
and uses no model memory when Gemini is doing the grading. If
sentence-transformers is not installed (the lightweight deploy, see
requirements-lite.txt) a plain token-overlap score is used instead, so
the fallback evaluator still works, just with less nuance.
"""

import re
import threading

_model = None
_model_failed = False
_lock = threading.Lock()


def _get_model():
    global _model, _model_failed
    if _model is not None or _model_failed:
        return _model
    with _lock:
        if _model is None and not _model_failed:
            try:
                from sentence_transformers import SentenceTransformer
                _model = SentenceTransformer("all-MiniLM-L6-v2")
            except Exception:  # not installed, or model download blocked
                _model_failed = True
    return _model


def _tokens(text: str):
    return set(re.findall(r"[a-z0-9+#]+", text.lower()))


def _overlap_score(answer: str, expected: str) -> float:
    exp = _tokens(expected)
    if not exp:
        return 0.0
    return len(_tokens(answer) & exp) / len(exp)


def get_similarity_score(answer: str, expected: str) -> float:
    model = _get_model()
    if model is None:
        return _overlap_score(answer, expected)

    import numpy as np

    a, b = model.encode([answer, expected])
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)
