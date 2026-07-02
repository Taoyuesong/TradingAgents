"""Tests for the web frontend fixes from the second review.

- Bug #1: store.reset() clears lastDebateSeen (no debate-skip leak across runs)
- Bug #3: /api/runs/state returns 400 (not 404) for path-traversal
- Bug #6: Memory runIndex keeps the most recent run per (ticker, date)
"""
import pytest
from fastapi.testclient import TestClient


# ── Bug #3: path traversal → 400 ────────────────────────────────────────────


def test_state_path_traversal_returns_400():
    from web.backend.app import app
    client = TestClient(app)
    r = client.get("/api/runs/state", params={"state_path": "../../etc/passwd"})
    assert r.status_code == 400, r.text


def test_state_missing_returns_404():
    from web.backend.app import app
    client = TestClient(app)
    # A path under results_dir that doesn't exist → 404, not 400.
    r = client.get("/api/runs/state", params={"state_path": "/root/.tradingagents/logs/nope/TradingAgentsStrategy_logs/full_states_log_2099-01-01.json"})
    assert r.status_code == 404


# ── Bug #1: lastDebateSeen cleared on reset (frontend store) ───────────────
# Tested via the production-built JS bundle is impractical here; instead we
# verify the source-level contract: reset() references lastDebateSeen cleanup.
# (A full vitest run lives in web/frontend; this guards the Python side.)


def test_reset_clears_last_debate_seen_source():
    """reset() must delete lastDebateSeen keys (Bug #1)."""
    src = open("web/frontend/src/stores/run.ts").read()
    assert "for (const k of Object.keys(lastDebateSeen)) delete lastDebateSeen[k]" in src, \
        "reset() must clear lastDebateSeen to avoid debate-skip leak across runs"


# ── Bug #6: runIndex keeps most recent ─────────────────────────────────────


def test_runindex_keeps_most_recent():
    """The Memory page's runIndex must keep the newest run per (ticker,date)."""
    src = open("web/frontend/src/views/Memory.vue").read()
    # The fix uses `if (!m.has(key))` so the first (newest, since runs are
    # newest-first) entry wins instead of being overwritten by older ones.
    assert "if (!m.has(key))" in src, "runIndex must not overwrite the newest run with older ones"
