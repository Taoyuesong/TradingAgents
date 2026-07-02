"""Run manager — drives LangGraph in a worker thread, streams events async.

LangGraph's ``graph.stream()`` is synchronous and blocks for minutes.  We
run it in a dedicated ``ThreadPoolExecutor`` worker and hand each chunk back
to the asyncio loop via ``loop.call_soon_threadsafe`` (the standard,
dependency-free cross-thread → loop bridge — it never blocks the worker).
The async WebSocket consumer drains the queue, runs
``tradingagents.stream_events.iter_events`` on each chunk, and sends the
typed events to the client.

A single ``_Final`` marker terminates the queue and carries the final state
+ signal (and any error).  The worker replicates ``propagate()``'s
persistence side effects (``_log_state`` / ``store_decision`` /
``process_signal``) so web runs appear in history just like CLI runs.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tradingagents.agents.utils.memory import TradingMemoryLog
from tradingagents.dataflows.utils import safe_ticker_component
from tradingagents.graph.trading_graph import TradingAgentsGraph
from tradingagents.stream_events import (
    AgentStatusEvent,
    ErrorEvent,
    EventContext,
    FinalEvent,
    StatsEvent,
    iter_events,
)

from .config import MAX_CONCURRENT_RUNS, build_config
from .schemas import SingleStockRequest

logger = logging.getLogger(__name__)

# Fixed agents that always run (mirrors cli/main.py MessageBuffer.FIXED_AGENTS)
_FIXED_AGENTS = [
    "Bull Researcher", "Bear Researcher", "Research Manager",
    "Trader",
    "Aggressive Analyst", "Neutral Analyst", "Conservative Analyst",
    "Portfolio Manager",
]
_ANALYST_NAMES = {
    "market": "Market Analyst",
    "social": "Sentiment Analyst",
    "news": "News Analyst",
    "fundamentals": "Fundamentals Analyst",
}
_REPORT_SECTIONS = [
    "market_report", "sentiment_report", "news_report", "fundamentals_report",
    "investment_plan", "trader_investment_plan", "final_trade_decision",
]


@dataclass
class _Final:
    """Queue terminator carrying the run's final state + signal (+ error)."""
    final_state: dict[str, Any]
    signal: str
    error: str | None = None
    attribution: dict | None = None  # web UI: decision attribution factors


# Plain end-of-stream sentinel for sector runs (their events already carry
# their own payloads, including a `final` event from stream_sector_scan).
_END = object()


@dataclass
class RunHandle:
    """Live handle for a single run, shared between the worker thread and the
    async WS consumer."""
    run_id: str
    kind: str
    queue: asyncio.Queue
    ctx: EventContext
    stats_handler: Any = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    status: str = "pending"  # pending | running | completed | error
    # Final event payload(s) (stored when the worker finishes) so a client
    # reconnecting AFTER completion gets the result instead of hanging on an
    # empty queue.
    final_events: list = field(default_factory=list)
    # Path to a JSONL file recording this run's event stream, for timeline
    # replay. Set by the worker; the WS consumer appends each sent event.
    events_log_path: str | None = None

    def cancel(self) -> None:
        self.cancel_event.set()


# Module-level registry + executor.  One worker thread per concurrent run.
_executor = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_RUNS, thread_name_prefix="ta-run")
_RUNS: dict[str, RunHandle] = {}
_RUNS_LOCK = threading.Lock()


def active_run_count() -> int:
    return sum(1 for h in _RUNS.values() if h.status in ("pending", "running"))


def _safe_put(loop: asyncio.AbstractEventLoop, queue: asyncio.Queue, item, handle: RunHandle) -> None:
    """Hand an item to the asyncio loop from a worker thread.

    Catches ``RuntimeError`` (raised when the loop has been closed, e.g. in
    tests using ``asyncio.run()``) so a still-running worker doesn't crash —
    it just stops draining. Production uvicorn keeps the loop alive, so this
    path never triggers in prod.
    """
    try:
        loop.call_soon_threadsafe(queue.put_nowait, item)
    except RuntimeError:
        handle.cancel_event.set()


def _make_event_logger(path: str | None):
    """Return a ``log(event: dict)`` callable that appends events as JSON lines.

    Used by the WS consumers to record the event stream for timeline replay.
    Returns a no-op when *path* is None (e.g. results_dir not configured).
    """
    if not path:
        return lambda _ev: None
    import json as _json
    from pathlib import Path as _Path
    _Path(path).parent.mkdir(parents=True, exist_ok=True)
    def _log(ev: dict) -> None:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(_json.dumps(ev, ensure_ascii=False) + "\n")
        except Exception as exc:
            logger.warning("event log write failed: %s", exc)
    return _log


def get_handle(run_id: str) -> RunHandle | None:
    return _RUNS.get(run_id)


def _init_ctx(selected_analysts: list[str]) -> EventContext:
    """Pre-populate agent_status + report_sections like MessageBuffer.init_for_analysis."""
    agent_status: dict[str, str] = {}
    for key in selected_analysts:
        if key in _ANALYST_NAMES:
            agent_status[_ANALYST_NAMES[key]] = "pending"
    for agent in _FIXED_AGENTS:
        agent_status[agent] = "pending"
    report_sections = {k: None for k in _REPORT_SECTIONS}
    return EventContext(
        selected_analysts=[a.lower() for a in selected_analysts],
        agent_status=agent_status,
        report_sections=report_sections,
    )


def _json_safe_final_state(final_state: dict[str, Any]) -> dict[str, Any]:
    """Reduce final_state to JSON-serializable report strings + debate dicts.

    Skips the raw ``messages`` list (LangChain message objects) which the
    frontend doesn't need and which aren't JSON-serializable.
    """
    def get(key):
        v = final_state.get(key, "")
        return v if isinstance(v, str) else str(v)

    ids = final_state.get("investment_debate_state") or {}
    rds = final_state.get("risk_debate_state") or {}

    def _debate(d, keys):
        return {k: (d.get(k, "") if isinstance(d, dict) else "") for k in keys}

    return {
        "company_of_interest": get("company_of_interest"),
        "trade_date": get("trade_date"),
        "market_report": get("market_report"),
        "sentiment_report": get("sentiment_report"),
        "news_report": get("news_report"),
        "fundamentals_report": get("fundamentals_report"),
        "investment_plan": get("investment_plan"),
        "trader_investment_plan": get("trader_investment_plan"),
        "final_trade_decision": get("final_trade_decision"),
        "investment_debate_state": _debate(ids, ["bull_history", "bear_history", "judge_decision"]),
        "risk_debate_state": _debate(rds, [
            "aggressive_history", "conservative_history", "neutral_history", "judge_decision",
        ]),
    }


def _extract_attribution(llm, decision_text: str, signal: str) -> dict | None:
    """One structured LLM call over the final decision → weighted factors.

    Returns ``{"factors": [...], "summary": str}`` or None on any failure
    (never blocks the run — attribution is a UI nicety).
    """
    if not decision_text or not signal:
        return None
    try:
        from tradingagents.agents.schemas import DecisionAttribution
        from tradingagents.agents.utils.structured import bind_structured

        structured = bind_structured(llm, DecisionAttribution, "Attribution")
        if structured is None:
            return None
        prompt = (
            "You are decomposing a portfolio manager's final decision into the "
            "factors that drove its rating. Assign each factor a weight 0-1 "
            "(weights sum to ~1.0) and a bullish/neutral/bearish signal.\n\n"
            f"Final rating: {signal}\n\n"
            f"Final decision:\n{decision_text[:4000]}\n\n"
            "Extract 3-6 factors ranked by weight."
        )
        result: DecisionAttribution = structured.invoke(prompt)
        return {
            "summary": result.summary,
            "factors": [
                {
                    "source": f.source,
                    "signal": f.signal.value,
                    "weight": f.weight,
                    "reason": f.reason,
                }
                for f in result.factors
            ],
        }
    except Exception as exc:
        logger.warning("web: attribution extraction failed: %s", exc)
        return None


def _worker_single(req: SingleStockRequest, handle: RunHandle, loop: asyncio.AbstractEventLoop) -> None:
    """Sync worker: drive graph.stream(), hand chunks to the loop, then persist."""
    handle.status = "running"
    trace: list[dict] = []
    try:
        config = build_config({
            "llm_provider": req.llm_provider,
            "deep_think_llm": req.deep_think_llm,
            "quick_think_llm": req.quick_think_llm,
            "max_debate_rounds": req.max_debate_rounds,
            "max_risk_discuss_rounds": req.max_risk_discuss_rounds,
            "output_language": req.output_language,
        })
        graph = TradingAgentsGraph(
            selected_analysts=tuple(req.selected_analysts),
            debug=True,
            config=config,
            callbacks=[handle.stats_handler] if handle.stats_handler else [],
        )
        # Replicate propagate()'s pre-stream setup.
        graph.ticker = req.ticker
        # Pre-flight data check: abort before the LLM pipeline if a selected
        # hard-data analyst has no data. Raises NoMarketDataError → caught
        # below → error event to the client.
        if req.asset_type == "stock":
            graph.preflight_data_check(req.ticker, req.trade_date, tuple(req.selected_analysts))
        handle.events_log_path = str(
            Path(graph.config["results_dir"])
            / safe_ticker_component(req.ticker)
            / "TradingAgentsStrategy_logs"
            / f"events_{req.trade_date}.jsonl"
        )
        past_context = graph.memory_log.get_past_context(req.ticker)
        instrument_context = graph.resolve_instrument_context(req.ticker, req.asset_type)
        init_state = graph.propagator.create_initial_state(
            req.ticker, req.trade_date,
            asset_type=req.asset_type,
            past_context=past_context,
            instrument_context=instrument_context,
        )
        args = graph.propagator.get_graph_args(
            callbacks=[handle.stats_handler] if handle.stats_handler else None,
        )

        for chunk in graph.graph.stream(init_state, **args):
            if handle.cancel_event.is_set():
                break
            trace.append(chunk)
            _safe_put(loop, handle.queue, chunk, handle)

        # Build final_state by merging chunks (values-mode each chunk is full
        # state, but merge defensively like the CLI).
        final_state: dict[str, Any] = {}
        for c in trace:
            final_state.update(c)

        # Replicate propagate()'s persistence side effects.
        signal = ""
        try:
            graph._log_state(req.trade_date, final_state)
        except Exception as exc:
            logger.warning("web: _log_state failed for %s: %s", req.ticker, exc)
        try:
            graph.memory_log.store_decision(
                ticker=req.ticker,
                trade_date=req.trade_date,
                final_trade_decision=final_state.get("final_trade_decision", ""),
            )
        except Exception as exc:
            logger.warning("web: store_decision failed for %s: %s", req.ticker, exc)
        try:
            signal = graph.process_signal(final_state.get("final_trade_decision", ""))
        except Exception as exc:
            logger.warning("web: process_signal failed for %s: %s", req.ticker, exc)

        # Decision attribution: one structured LLM call over the final decision
        # to surface "why this rating" as weighted factors. Best-effort — skip
        # silently on any failure so it never blocks the run.
        attribution = _extract_attribution(
            graph.quick_thinking_llm,
            final_state.get("final_trade_decision", ""),
            signal,
        )

        handle.status = "completed"
        marker = _Final(
            final_state=_json_safe_final_state(final_state),
            signal=signal,
            attribution=attribution,
        )
    except Exception as exc:
        logger.exception("web: single-stock run %s failed", handle.run_id)
        handle.status = "error"
        marker = _Final(final_state={}, signal="", error=str(exc))

    # Store the final payload for late-reconnect clients, then terminate the queue.
    attr_ev = {"type": "attribution", "attribution": marker.attribution} if marker.attribution else None
    if marker.error:
        handle.final_events = [
            {"type": "error", "message": marker.error, "recoverable": False},
            *([attr_ev] if attr_ev else []),
            {"type": "final", "signal": marker.signal, "final_state": marker.final_state},
        ]
    else:
        handle.final_events = [
            *([attr_ev] if attr_ev else []),
            {"type": "final", "signal": marker.signal, "final_state": marker.final_state},
        ]
    _safe_put(loop, handle.queue, marker, handle)


def start_single_stock(req: SingleStockRequest, loop: asyncio.AbstractEventLoop) -> RunHandle:
    """Create a RunHandle and launch the worker thread for a single-stock run."""
    from cli.stats_handler import StatsCallbackHandler

    run_id = f"single-{uuid.uuid4().hex[:8]}"
    queue: asyncio.Queue = asyncio.Queue(maxsize=256)
    ctx = _init_ctx(req.selected_analysts)
    handle = RunHandle(
        run_id=run_id, kind="single", queue=queue, ctx=ctx,
        stats_handler=StatsCallbackHandler(),
    )
    with _RUNS_LOCK:
        _RUNS[run_id] = handle
    _executor.submit(_worker_single, req, handle, loop)
    return handle


def _worker_sector(req, handle: RunHandle, loop: asyncio.AbstractEventLoop) -> None:
    """Sync worker: drive graph.stream_sector_scan(), forward each event dict."""
    from .schemas import SectorScanRequest  # noqa (type only)
    handle.status = "running"
    try:
        config = build_config({})
        graph = TradingAgentsGraph(
            selected_analysts=("market", "fundamentals"),
            debug=True,
            config=config,
            callbacks=[handle.stats_handler] if handle.stats_handler else [],
        )
        handle.events_log_path = str(
            Path(graph.config["results_dir"])
            / TradingAgentsGraph._safe_board_dir(req.board)
            / "SectorScan_logs"
            / f"events_{req.trade_date}.jsonl"
        )
        for ev in graph.stream_sector_scan(
            board_name=req.board, trade_date=req.trade_date,
            region=req.region, classification=req.classification,
            top_n=req.top_n, run_deep=req.run_deep,
        ):
            if handle.cancel_event.is_set():
                break
            # Capture the final event for late-reconnect clients.
            if ev.get("type") == "final":
                handle.final_events = [ev]
            _safe_put(loop, handle.queue, ev, handle)
        handle.status = "completed"
    except Exception as exc:
        logger.exception("web: sector run %s failed", handle.run_id)
        handle.status = "error"
        err_ev = {"type": "error", "message": str(exc), "recoverable": False}
        handle.final_events = [err_ev]
        _safe_put(loop, handle.queue, err_ev, handle)
    _safe_put(loop, handle.queue, _END, handle)


def start_sector_scan(req, loop: asyncio.AbstractEventLoop) -> RunHandle:
    """Create a RunHandle and launch the worker thread for a sector scan."""
    from cli.stats_handler import StatsCallbackHandler

    run_id = f"sector-{uuid.uuid4().hex[:8]}"
    queue: asyncio.Queue = asyncio.Queue(maxsize=256)
    ctx = _init_ctx(["market", "fundamentals"])  # per-stock propagate uses these
    handle = RunHandle(
        run_id=run_id, kind="sector", queue=queue, ctx=ctx,
        stats_handler=StatsCallbackHandler(),
    )
    with _RUNS_LOCK:
        _RUNS[run_id] = handle
    _executor.submit(_worker_sector, req, handle, loop)
    return handle


async def stream_sector_events(handle: RunHandle, send_json) -> None:
    """Drain a sector run's queue and forward each event dict via ``send_json``.

    Sector events are already typed (``stream_sector_scan`` yields them);
    no ``iter_events`` extraction needed.  Polls stats every 500ms like the
    single-stock path.  Stops on the ``_END`` sentinel.
    """
    sent_stats: tuple[int, int, int, int] | None = None
    log_event = _make_event_logger(handle.events_log_path)

    async def poll_stats():
        nonlocal sent_stats
        while True:
            await asyncio.sleep(0.5)
            if handle.stats_handler is None:
                continue
            try:
                s = handle.stats_handler.get_stats()
            except Exception:
                continue
            snap = (s["llm_calls"], s["tool_calls"], s["tokens_in"], s["tokens_out"])
            if snap != sent_stats:
                sent_stats = snap
                await send_json(StatsEvent(
                    llm_calls=snap[0], tool_calls=snap[1],
                    tokens_in=snap[2], tokens_out=snap[3],
                ).model_dump())

    stats_task = asyncio.create_task(poll_stats())
    try:
        while True:
            item = await handle.queue.get()
            if item is _END:
                break
            if isinstance(item, dict):
                log_event(item)
                await send_json(item)
    finally:
        stats_task.cancel()


async def stream_events(handle: RunHandle, send_json) -> None:
    """Drain the run's queue, emit typed events via ``send_json``.

    Also polls ``stats_handler`` every 500ms and emits StatsEvent snapshots.
    Returns when the ``_Final`` marker arrives.
    """
    sent_stats: tuple[int, int, int, int] | None = None
    log_event = _make_event_logger(handle.events_log_path)

    async def poll_stats():
        nonlocal sent_stats
        while True:
            await asyncio.sleep(0.5)
            if handle.stats_handler is None:
                continue
            try:
                s = handle.stats_handler.get_stats()
            except Exception:
                continue
            snap = (s["llm_calls"], s["tool_calls"], s["tokens_in"], s["tokens_out"])
            if snap != sent_stats:
                sent_stats = snap
                await send_json(StatsEvent(
                    llm_calls=snap[0], tool_calls=snap[1],
                    tokens_in=snap[2], tokens_out=snap[3],
                ).model_dump())

    stats_task = asyncio.create_task(poll_stats())
    try:
        while True:
            item = await handle.queue.get()
            if isinstance(item, _Final):
                if item.error:
                    ev = ErrorEvent(message=item.error).model_dump(); log_event(ev); await send_json(ev)
                if item.attribution:
                    ev = {"type": "attribution", "attribution": item.attribution}; log_event(ev); await send_json(ev)
                ev = FinalEvent(
                    signal=item.signal, final_state=item.final_state,
                ).model_dump(); log_event(ev); await send_json(ev)
                break
            # Regular chunk → extract + send events.
            for ev in iter_events(item, handle.ctx):
                d = ev.model_dump(); log_event(d); await send_json(d)
    finally:
        stats_task.cancel()
        with _RUNS_LOCK:
            # Keep the handle around for history/replay, but mark done.
            pass
