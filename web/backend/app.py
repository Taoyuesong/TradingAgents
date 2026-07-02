"""FastAPI app — REST + WebSocket for the TradingAgents demo frontend.

Run (dev):  uvicorn web.backend.app:app --reload
Run (prod): build the Vue SPA, then this app serves it via StaticFiles.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from tradingagents.agents.utils.memory import TradingMemoryLog
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.llm_clients.model_catalog import MODEL_OPTIONS, get_model_options

from . import history, runner
from .config import CORS_ORIGINS, MAX_CONCURRENT_RUNS
from .schemas import (
    MemoryEntryOut,
    ModelOption,
    ProviderOption,
    RunStarted,
    SectorScanRequest,
    SingleStockRequest,
)

logger = logging.getLogger(__name__)

app = FastAPI(title="TradingAgents Web", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "active_runs": runner.active_run_count(),
        "max_concurrent_runs": MAX_CONCURRENT_RUNS,
    }


# ── Config endpoints ────────────────────────────────────────────────────────

@app.get("/api/config/providers", response_model=list[ProviderOption])
async def list_providers():
    """List available LLM providers (keys from the model catalog)."""
    return [ProviderOption(key=k, label=k) for k in MODEL_OPTIONS.keys()]


@app.get("/api/config/models", response_model=list[ModelOption])
async def list_models(provider: str, mode: str = "deep"):
    """List model options for a provider + mode (deep|quick)."""
    try:
        return [ModelOption(label=lbl, value=val) for lbl, val in get_model_options(provider, mode)]
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown provider/mode: {provider}/{mode}")


@app.get("/api/config/defaults")
async def get_defaults():
    """Current server-side provider/model defaults (from env-loaded config)."""
    from tradingagents.llm_clients.model_catalog import get_pricing
    deep = DEFAULT_CONFIG.get("deep_think_llm")
    quick = DEFAULT_CONFIG.get("quick_think_llm")
    deep_p = get_pricing(deep) if deep else None
    quick_p = get_pricing(quick) if quick else None
    return {
        "llm_provider": DEFAULT_CONFIG.get("llm_provider"),
        "deep_think_llm": deep,
        "quick_think_llm": quick,
        "output_language": DEFAULT_CONFIG.get("output_language"),
        "pricing": {
            "deep": {"in_per_mtok": deep_p[0], "out_per_mtok": deep_p[1]} if deep_p else None,
            "quick": {"in_per_mtok": quick_p[0], "out_per_mtok": quick_p[1]} if quick_p else None,
        },
        "note": "API keys are read from server env / .env, never from requests.",
    }


# ── Run launch ──────────────────────────────────────────────────────────────

@app.post("/api/runs/single", response_model=RunStarted)
async def start_single(req: SingleStockRequest):
    if runner.active_run_count() >= MAX_CONCURRENT_RUNS:
        raise HTTPException(status_code=429, detail="Too many concurrent runs; try again later.")
    loop = asyncio.get_running_loop()
    handle = runner.start_single_stock(req, loop)
    return RunStarted(
        run_id=handle.run_id, kind="single",
        ws_url=f"/api/runs/{handle.run_id}/stream",
    )


@app.post("/api/runs/sector", response_model=RunStarted)
async def start_sector(req: SectorScanRequest):
    if runner.active_run_count() >= MAX_CONCURRENT_RUNS:
        raise HTTPException(status_code=429, detail="Too many concurrent runs; try again later.")
    loop = asyncio.get_running_loop()
    handle = runner.start_sector_scan(req, loop)
    return RunStarted(
        run_id=handle.run_id, kind="sector",
        ws_url=f"/api/runs/{handle.run_id}/stream",
    )


@app.post("/api/runs/{run_id}/cancel")
async def cancel_run(run_id: str):
    """Cancel a live run. The worker stops on the next chunk boundary and
    emits a final event from whatever partial state it has."""
    handle = runner.get_handle(run_id)
    if handle is None:
        raise HTTPException(status_code=404, detail="Unknown run_id")
    if handle.status in ("completed", "error"):
        return {"run_id": run_id, "status": handle.status}
    handle.cancel()
    return {"run_id": run_id, "status": "cancelling"}


# ── WebSocket event stream ──────────────────────────────────────────────────

@app.websocket("/api/runs/{run_id}/stream")
async def run_stream(ws: WebSocket, run_id: str):
    handle = runner.get_handle(run_id)
    if handle is None:
        await ws.accept()
        await ws.send_json({"type": "error", "message": f"Unknown run_id: {run_id}", "recoverable": False})
        await ws.close(code=1008)
        return
    await ws.accept()

    # Late reconnect: the run already finished. Replay the stored final
    # event(s) and close — don't block on an empty queue.
    if handle.status in ("completed", "error") and handle.final_events:
        for ev in handle.final_events:
            await ws.send_json(ev)
        await ws.close()
        return

    async def send_json(payload: dict):
        await ws.send_json(payload)

    try:
        # Sector runs stream pre-typed events; single-stock runs stream
        # LangGraph chunks that need iter_events extraction.
        if handle.kind == "sector":
            await runner.stream_sector_events(handle, send_json)
        else:
            await runner.stream_events(handle, send_json)
    except WebSocketDisconnect:
        logger.info("WS disconnected for run %s", run_id)
        handle.cancel()
    except Exception as exc:
        logger.exception("WS error for run %s", run_id)
        try:
            await ws.send_json({"type": "error", "message": str(exc), "recoverable": False})
        except Exception:
            pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass


# ── History + memory ────────────────────────────────────────────────────────

@app.get("/api/runs")
async def list_runs():
    return [r.model_dump() for r in history.list_runs()]


@app.get("/api/runs/state")
async def get_run_state(state_path: str):
    try:
        data = history.get_run(state_path)
    except ValueError as exc:
        # Path traversal attempt → 400 (consistent with /api/runs/report).
        raise HTTPException(status_code=400, detail=str(exc))
    if data is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return data


@app.get("/api/runs/events")
async def get_run_events(state_path: str):
    """Return the recorded event stream (JSONL) for timeline replay.

    The events file lives next to the state snapshot: ``events_<date>.jsonl``
    in the same directory as ``full_states_log_<date>.json`` /
    ``scan_state_<date>.json``.
    """
    from pathlib import Path
    base = Path(DEFAULT_CONFIG["results_dir"])
    p = Path(state_path)
    try:
        p.resolve().relative_to(base.resolve())
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    # Derive the events JSONL path from the state path.
    events_path = p.parent / p.name.replace("full_states_log_", "events_").replace("scan_state_", "events_").replace(".json", ".jsonl")
    if not events_path.is_file():
        raise HTTPException(status_code=404, detail="No event stream recorded for this run")
    try:
        lines = events_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(l) for l in lines if l.strip()]
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read events: {exc}")


@app.get("/api/memory", response_model=list[MemoryEntryOut])
async def list_memory():
    log = TradingMemoryLog(DEFAULT_CONFIG)
    entries = log.load_entries()
    return [MemoryEntryOut(**e) for e in entries]


@app.get("/api/runs/report")
async def get_report_file(report_dir: str, name: str):
    """Serve a single Markdown report file from a run's report dir.

    ``name`` may include subdirs like ``1_analysts/market.md``.
    """
    base = Path(DEFAULT_CONFIG["results_dir"])
    try:
        root = Path(report_dir).resolve()
        root.relative_to(base.resolve())
    except (ValueError, OSError):
        raise HTTPException(status_code=400, detail="Invalid report_dir")
    target = (root / name).resolve()
    try:
        target.relative_to(root)
    except (ValueError, OSError):
        raise HTTPException(status_code=400, detail="Invalid name")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Report file not found")
    return FileResponse(str(target), media_type="text/markdown")


# ── Production: serve the built Vue SPA ─────────────────────────────────────

_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _FRONTEND_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=_FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    async def spa(full_path: str):
        # API routes are matched above; anything else falls through to the SPA.
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404)
        index = _FRONTEND_DIST / "index.html"
        return FileResponse(index) if index.is_file() else HTTPException(404)
