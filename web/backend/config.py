"""Web-backend configuration and request → tradingagents config merge."""

from __future__ import annotations

import os
from typing import Any

from tradingagents.default_config import DEFAULT_CONFIG

# Max concurrent analysis runs. Each holds a worker thread + an LLM session
# for minutes; cap to protect a demo box.
MAX_CONCURRENT_RUNS = int(os.environ.get("TRADINGAGENTS_WEB_MAX_RUNS", "3"))

# Allowed CORS origins for the Vite dev server (default 5173) and the
# single-port production build (same origin).
CORS_ORIGINS = os.environ.get(
    "TRADINGAGENTS_WEB_CORS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000",
).split(",")


def build_config(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge a run request's overrides over the package DEFAULT_CONFIG.

    API keys are NEVER taken from the request — they come from the server
    env / .env that DEFAULT_CONFIG already loaded.  Only model / provider /
    debate-depth / language selections are overridable per request.
    """
    config = DEFAULT_CONFIG.copy()
    if not overrides:
        return config

    overrideable = (
        "llm_provider", "deep_think_llm", "quick_think_llm", "backend_url",
        "max_debate_rounds", "max_risk_discuss_rounds", "output_language",
        "analyst_concurrency_limit", "temperature",
    )
    for key in overrideable:
        val = overrides.get(key)
        if val is not None and val != "":
            config[key] = val
    return config
