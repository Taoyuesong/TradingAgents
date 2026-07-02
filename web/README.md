# TradingAgents Web Frontend

A demonstration web UI for the TradingAgents multi-agent trading framework. Watch
the 15-agent pipeline unfold in real time — analysts thinking, tools firing, the
bull/bear and risk debates, and the final portfolio decision — plus a sector-scan
mode, history replay, and the decision-memory timeline.

Built as a FastAPI + WebSocket backend that **reuses the existing `tradingagents`
package** (no duplicated logic) and a Vue 3 + TypeScript SPA.

## Architecture

```
web/
  backend/         FastAPI app + WS event stream + filesystem history scanner
  frontend/        Vue 3 + Vite + Pinia + vue-flow SPA
tradingagents/stream_events.py   shared LangGraph chunk → event extraction
                                   (used by BOTH the CLI and the web backend)
```

The core reuse: `tradingagents/stream_events.py` extracts typed `StreamEvent`s
from LangGraph's `graph.stream(..., stream_mode="values")` chunks. The CLI's
`run_analysis` loop and the web backend's runner both call `iter_events()` —
one source of truth.

**Sync-in-async bridge**: LangGraph's `.stream()` blocks for minutes. The runner
drives it in a dedicated `ThreadPoolExecutor` worker and hands each chunk back to
the asyncio loop via `loop.call_soon_threadsafe(queue.put_nowait, chunk)`. The
WebSocket consumer drains the queue, runs `iter_events`, and sends typed events.
The event loop never blocks — `/api/health` stays responsive during a multi-minute
run.

## Quick start

### 1. Install (one time)

```bash
# from the repo root
uv pip install -e ".[web]"
cd web/frontend && npm install
```

### 2. Run (dev mode — two processes)

```bash
# terminal 1: backend
uvicorn web.backend.app:app --reload --port 8000

# terminal 2: frontend (Vite, proxies /api → :8000)
cd web/frontend && npm run dev
```

Open http://localhost:5173

### 3. Run (prod mode — single port)

```bash
cd web/frontend && npm run build          # builds dist/
cd ../.. && uvicorn web.backend.app:app --port 8000
```

Open http://localhost:8000 — FastAPI serves the built SPA on `/` and the API on
`/api/*`.

## Configuration

- **LLM provider / model / API keys**: read from the server's `.env` /
  `TRADINGAGENTS_*` env vars (the same config the CLI uses). Keys are **never**
  accepted from web requests — the UI only shows the configured provider/model.
- `TRADINGAGENTS_WEB_MAX_RUNS` (default 3): max concurrent analysis runs.
- `TRADINGAGENTS_WEB_CORS`: comma-separated allowed origins for the dev server.

## What you can do

| Page | What it shows |
|------|---------------|
| `/run/new` | Launch a **single-stock** analysis (ticker/date/analysts) or a **sector scan** (board/region/classification/top-n). |
| `/run/:runId` | **Live run**: animated DAG (15 single-stock nodes or 4 sector phases), streaming Markdown reports, debate arena (Bull/Bear + Aggressive/Conservative/Neutral), live LLM/tool/token stats, per-stock list for sector scans. |
| `/history` | Past runs from `~/.tradingagents/logs`. Click a row to **replay** the persisted state through the same DAG/report/debate UI. |
| `/memory` | `trading_memory.md` entries — pending vs resolved, ratings, raw/alpha returns, reflections. Resolved entries link to their replay. |

## REST + WS API

| Endpoint | Purpose |
|----------|---------|
| `GET /api/health` | Liveness + active run count |
| `GET /api/config/providers` · `/api/config/models` · `/api/config/defaults` | Provider/model catalog (reuses `model_catalog`) |
| `POST /api/runs/single` · `POST /api/runs/sector` | Start a run → `{run_id, ws_url}` |
| `WS /api/runs/{run_id}/stream` | Typed event stream (see `tradingagents/stream_events.py`) |
| `GET /api/runs` · `GET /api/runs/state` | Filesystem history scan (no DB) |
| `GET /api/memory` | `TradingMemoryLog.load_entries()` |
| `GET /api/runs/report` | Serve a persisted Markdown report file |

## Event types

Emitted over the WebSocket (single-stock via `iter_events`, sector via
`stream_sector_scan`):

`agent_status` · `message` · `tool_call` · `report_section` · `stats` · `final` ·
`error` (single-stock); `phase` · `shortlist` · `per_stock_status` ·
`per_stock_result` (sector, in addition to the shared `report_section`/`final`/`error`).

## Dev hook

Append `?dev=1` to expose `window.__runStore` (the Pinia store) for automated
testing — dispatch synthetic `StreamEvent`s to verify rendering without a live
LLM. Inert in production (only activates with the query param; exposes no
secrets).
