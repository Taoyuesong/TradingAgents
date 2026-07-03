# TradingAgents/graph/trading_graph.py

import json
import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yfinance as yf
from langgraph.prebuilt import ToolNode

# Import the abstract tool methods from agent_utils
from tradingagents.agents.utils.agent_utils import (
    build_instrument_context,
    get_balance_sheet,
    get_board_components,
    get_board_fund_flow,
    get_board_index_trend,
    get_board_list,
    get_cashflow,
    get_fundamentals,
    get_global_news,
    get_income_statement,
    get_indicators,
    get_insider_transactions,
    get_macro_indicators,
    get_news,
    get_prediction_markets,
    get_stock_data,
    get_verified_market_snapshot,
    resolve_instrument_identity,
)
from tradingagents.agents.utils.rating import parse_rating
from tradingagents.agents.utils.memory import TradingMemoryLog
from tradingagents.dataflows.config import set_config
from tradingagents.dataflows.utils import safe_ticker_component
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.llm_clients import create_llm_client

from .checkpointer import checkpoint_step, clear_checkpoint, get_checkpointer, thread_id
from .conditional_logic import ConditionalLogic
from .propagation import Propagator
from .reflection import Reflector
from .sector_graph import SectorGraphSetup
from .setup import GraphSetup
from .signal_processing import SignalProcessor

logger = logging.getLogger(__name__)


class TradingAgentsGraph:
    """Main class that orchestrates the trading agents framework."""

    def __init__(
        self,
        selected_analysts=("market", "social", "news", "fundamentals"),
        debug=False,
        config: dict[str, Any] = None,
        callbacks: list | None = None,
    ):
        """Initialize the trading agents graph and components.

        Args:
            selected_analysts: List of analyst types to include
            debug: Whether to run in debug mode
            config: Configuration dictionary. If None, uses default config
            callbacks: Optional list of callback handlers (e.g., for tracking LLM/tool stats)
        """
        self.debug = debug
        self.config = config or DEFAULT_CONFIG
        self.callbacks = callbacks or []

        # Update the interface's config
        set_config(self.config)

        # Create necessary directories
        os.makedirs(self.config["data_cache_dir"], exist_ok=True)
        os.makedirs(self.config["results_dir"], exist_ok=True)

        # Initialize LLMs with provider-specific thinking configuration
        llm_kwargs = self._get_provider_kwargs()

        # Add callbacks to kwargs if provided (passed to LLM constructor)
        if self.callbacks:
            llm_kwargs["callbacks"] = self.callbacks

        deep_client = create_llm_client(
            provider=self.config["llm_provider"],
            model=self.config["deep_think_llm"],
            base_url=self.config.get("backend_url"),
            **llm_kwargs,
        )
        quick_client = create_llm_client(
            provider=self.config["llm_provider"],
            model=self.config["quick_think_llm"],
            base_url=self.config.get("backend_url"),
            **llm_kwargs,
        )

        self.deep_thinking_llm = deep_client.get_llm()
        self.quick_thinking_llm = quick_client.get_llm()

        self.memory_log = TradingMemoryLog(self.config)

        # Create tool nodes
        self.tool_nodes = self._create_tool_nodes()

        # Initialize components
        self.conditional_logic = ConditionalLogic(
            max_debate_rounds=self.config["max_debate_rounds"],
            max_risk_discuss_rounds=self.config["max_risk_discuss_rounds"],
            max_sector_tool_rounds=self.config.get("max_sector_tool_rounds", 3),
        )
        self.graph_setup = GraphSetup(
            self.quick_thinking_llm,
            self.deep_thinking_llm,
            self.tool_nodes,
            self.conditional_logic,
            analyst_concurrency_limit=self.config.get("analyst_concurrency_limit", 1),
        )

        self.propagator = Propagator(
            max_recur_limit=self.config.get("max_recur_limit", 100),
        )
        self.reflector = Reflector(self.quick_thinking_llm)
        self.signal_processor = SignalProcessor(self.quick_thinking_llm)

        # State tracking
        self.curr_state = None
        self.ticker = None
        self.selected_analysts = tuple(selected_analysts)
        self.log_states_dict = {}  # date to full state dict

        # Set up the main single-stock analysis graph
        self.workflow = self.graph_setup.setup_graph(selected_analysts)
        self.graph = self.workflow.compile()
        self._checkpointer_ctx = None

        # Set up the sector scanning graph (lightweight, no debate nodes)
        self.sector_graph_setup = SectorGraphSetup(
            self.quick_thinking_llm,
            self.deep_thinking_llm,
            self.tool_nodes["sector"],
            self.conditional_logic,
        )
        self.sector_workflow = self.sector_graph_setup.setup_graph()
        self.sector_graph = self.sector_workflow.compile()

    def _get_provider_kwargs(self) -> dict[str, Any]:
        """Get provider-specific kwargs for LLM client creation."""
        kwargs = {}
        provider = self.config.get("llm_provider", "").lower()

        if provider == "google":
            thinking_level = self.config.get("google_thinking_level")
            if thinking_level:
                kwargs["thinking_level"] = thinking_level

        elif provider == "openai":
            reasoning_effort = self.config.get("openai_reasoning_effort")
            if reasoning_effort:
                kwargs["reasoning_effort"] = reasoning_effort

        elif provider == "anthropic":
            effort = self.config.get("anthropic_effort")
            if effort:
                kwargs["effort"] = effort

        # Sampling temperature is cross-provider: forward it whenever set.
        # float() here so a value coming from a TRADINGAGENTS_TEMPERATURE env
        # string ("0.2") works the same as a programmatic float.
        temperature = self.config.get("temperature")
        if temperature is not None and temperature != "":
            kwargs["temperature"] = float(temperature)

        return kwargs

    def _create_tool_nodes(self) -> dict[str, ToolNode]:
        """Create tool nodes for different data sources using abstract methods."""
        return {
            "market": ToolNode(
                [
                    # Core stock data tools
                    get_stock_data,
                    # Technical indicators
                    get_indicators,
                    # Deterministic verification snapshot (bound to the analyst
                    # LLM and required by its prompt; must be executable here or
                    # the call fails and the model reports it "unavailable").
                    get_verified_market_snapshot,
                ]
            ),
            "social": ToolNode(
                [
                    # News tools for social media analysis
                    get_news,
                ]
            ),
            "news": ToolNode(
                [
                    # News and insider information
                    get_news,
                    get_global_news,
                    get_insider_transactions,
                    get_macro_indicators,
                    get_prediction_markets,
                ]
            ),
            "fundamentals": ToolNode(
                [
                    # Fundamental analysis tools
                    get_fundamentals,
                    get_balance_sheet,
                    get_cashflow,
                    get_income_statement,
                ]
            ),
            "sector": ToolNode(
                [
                    get_board_components,
                    get_board_list,
                    get_board_index_trend,
                    get_board_fund_flow,
                ]
            ),
        }

    def _resolve_benchmark(self, ticker: str) -> str:
        """Pick the benchmark ticker for alpha calculation against ``ticker``.

        ``config["benchmark_ticker"]`` overrides everything when set; otherwise
        the suffix map matches the ticker's exchange suffix (e.g. ``.T`` for
        Tokyo). US-listed tickers without a dotted suffix fall through to the
        empty-suffix entry (SPY by default). Unrecognised suffixes (including
        US tickers with dots like ``BRK.B``) also fall back to the empty-suffix
        entry, which is the right default because the alpha calculation works
        in USD.
        """
        explicit = self.config.get("benchmark_ticker")
        if explicit:
            return explicit
        benchmark_map = self.config.get("benchmark_map", {})
        ticker_upper = ticker.upper()
        for suffix, benchmark in benchmark_map.items():
            if suffix and ticker_upper.endswith(suffix.upper()):
                return benchmark
        return benchmark_map.get("", "SPY")

    def preflight_data_check(
        self, ticker: str, trade_date: str,
        selected_analysts: tuple[str, ...] | None = None,
    ) -> None:
        """Probe each selected hard-data analyst's primary data source BEFORE
        the LLM pipeline runs.

        **Market (price/OHLCV) data is essential** — if it's unavailable the
        run aborts (no basis for any technical/market analysis).  Fundamentals
        is non-fatal: if both yfinance and the pywencai fallback come up empty,
        the fundamentals analyst writes a "data limited" report and the rest
        of the pipeline (market, sentiment, news, debate) still produces a
        grounded analysis.  News/social are soft data and never gated.
        """
        from tradingagents.dataflows.errors import NoMarketDataError
        from tradingagents.dataflows.interface import route_to_vendor

        analysts = selected_analysts or self.selected_analysts
        start = (datetime.strptime(str(trade_date), "%Y-%m-%d")
                 - timedelta(days=30)).strftime("%Y-%m-%d")

        def _probe(key: str, fn: Any) -> bool:
            """Return True if the probe got real data, False if no data."""
            try:
                result = fn() or ""
            except Exception as exc:
                logger.warning("preflight %s probe raised for %s: %s", key, ticker, exc)
                return False
            if not result.strip() or "NO_DATA_AVAILABLE" in result:
                return False
            return True

        # Market data is a hard requirement.
        if "market" in analysts:
            if not _probe("market", lambda: route_to_vendor(
                "get_stock_data", ticker, start, str(trade_date)
            )):
                raise NoMarketDataError(
                    ticker,
                    canonical=ticker,
                    detail=(
                        f"Market (price/OHLCV) data could not be obtained for "
                        f"'{ticker}' on {trade_date}. Aborting before analysis "
                        f"— without price data there is no basis for analysis. "
                        f"Check the data source / network and retry."
                    ),
                )

        # Fundamentals is non-fatal: warn and continue if it comes up empty.
        if "fundamentals" in analysts:
            if not _probe("fundamentals", lambda: route_to_vendor(
                "get_fundamentals", ticker, str(trade_date)
            )):
                logger.warning(
                    "preflight: fundamentals data unavailable for %s; "
                    "continuing — fundamentals analyst will report limited data.",
                    ticker,
                )

    def _fetch_returns(
        self, ticker: str, trade_date: str, holding_days: int = 5,
        benchmark: str = "SPY",
    ) -> tuple[float | None, float | None, int | None]:
        """Fetch raw and alpha return for ticker over holding_days from trade_date.

        ``benchmark`` is the index used as the alpha baseline (resolved by the
        caller via ``_resolve_benchmark``). Returns ``(raw_return, alpha_return,
        actual_holding_days)`` or ``(None, None, None)`` if price data is
        unavailable (too recent, delisted, or network error).
        """
        from tradingagents.dataflows.symbol_utils import normalize_symbol

        try:
            start = datetime.strptime(trade_date, "%Y-%m-%d")
            end = start + timedelta(days=holding_days + 7)  # buffer for weekends/holidays
            end_str = end.strftime("%Y-%m-%d")

            # Normalize so the realized-return lookup hits the same instrument
            # the analysis priced (e.g. XAUUSD -> GC=F) (#984). The benchmark is
            # already a canonical Yahoo symbol from ``_resolve_benchmark``.
            stock = yf.Ticker(normalize_symbol(ticker)).history(start=trade_date, end=end_str)
            bench = yf.Ticker(benchmark).history(start=trade_date, end=end_str)

            if len(stock) < 2 or len(bench) < 2:
                return None, None, None

            actual_days = min(holding_days, len(stock) - 1, len(bench) - 1)
            raw = float(
                (stock["Close"].iloc[actual_days] - stock["Close"].iloc[0])
                / stock["Close"].iloc[0]
            )
            bench_ret = float(
                (bench["Close"].iloc[actual_days] - bench["Close"].iloc[0])
                / bench["Close"].iloc[0]
            )
            alpha = raw - bench_ret
            return raw, alpha, actual_days
        except Exception as e:
            logger.warning(
                "Could not resolve outcome for %s on %s vs %s (will retry next run): %s",
                ticker, trade_date, benchmark, e,
            )
            return None, None, None

    def _fetch_board_return(
        self,
        board_name: str,
        trade_date: str,
        region: str = "CN",
        classification: str = "industry",
        holding_days: int = 21,
    ) -> float | None:
        """Fetch sector / board index return over *holding_days* from *trade_date*.

        CN region uses akshare's ``stock_board_industry_hist_em``; US region
        uses yfinance's ``Sector.ticker.history``.  Returns ``None`` when
        price data is unavailable.
        """
        from datetime import timedelta

        try:
            start = datetime.strptime(trade_date, "%Y-%m-%d")
            end = start + timedelta(days=holding_days + 7)
        except (ValueError, TypeError):
            return None

        try:
            vendor_cfg = self.config.get("sector_data_vendors", {}).get("CN", "")
            if region == "CN" and "akshare" in vendor_cfg:
                import akshare as ak
                if classification == "concept":
                    # Concept boards use a different akshare endpoint and a
                    # different period vocabulary ("daily" vs "日k").
                    df = ak.stock_board_concept_hist_em(
                        symbol=board_name,
                        start_date=start.strftime("%Y%m%d"),
                        end_date=end.strftime("%Y%m%d"),
                        period="daily",
                        adjust="qfq",
                    )
                else:
                    df = ak.stock_board_industry_hist_em(
                        symbol=board_name,
                        start_date=start.strftime("%Y%m%d"),
                        end_date=end.strftime("%Y%m%d"),
                        period="日k",
                        adjust="qfq",
                    )
                if df is None or df.empty or len(df) < 2:
                    return None
                closes = df["收盘"].astype(float)
                actual_days = min(holding_days, len(closes) - 1)
                return float((closes.iloc[actual_days] - closes.iloc[0]) / closes.iloc[0])
            else:
                # US / yfinance path: Sector.ticker.history()
                sector = yf.Sector(board_name)
                bench_hist = sector.ticker.history(
                    start=trade_date,
                    end=end.strftime("%Y-%m-%d"),
                )
                if len(bench_hist) < 2:
                    return None
                closes = bench_hist["Close"]
                actual_days = min(holding_days, len(closes) - 1)
                return float((closes.iloc[actual_days] - closes.iloc[0]) / closes.iloc[0])
        except Exception as exc:
            logger.warning(
                "Could not fetch board return for %s (region=%s): %s",
                board_name, region, exc,
            )
            return None

    @staticmethod
    def _parse_shortlist_from_decision(decision_text: str) -> list[str]:
        """Extract ticker symbols from a sector scan DECISION block.

        Looks for numbered list entries like ``1. 002371.SZ (北方华创) — Buy``
        """
        import re
        pattern = re.compile(r'\d+\.\s+([A-Za-z0-9.]+)\s*\(')
        matches = pattern.findall(decision_text)
        return list(dict.fromkeys(matches))  # dedup, preserve order

    def _reflect_on_sector_decision(self, entry: dict) -> dict | None:
        """Reflect on a past sector scan decision once outcomes are known.

        Parses the shortlist from the decision text, fetches actual returns
        for each recommended stock and the board index, then calls the LLM
        to produce a reflection.
        """
        board_name = entry["ticker"].replace("sector:", "", 1)
        trade_date = entry["date"]
        decision_text = entry.get("decision", "")

        # Parse classification / region from the stored DECISION block so we
        # pick the right board-index endpoint (industry vs concept).
        classification = "industry"
        m = re.search(r"Classification:\s*(\S+)", decision_text)
        if m:
            classification = m.group(1).strip().lower()
        region = "CN"
        m = re.search(r"Region:\s*(\S+)", decision_text)
        if m:
            region = m.group(1).strip().upper()

        holding_days = self.config.get("sector_scan_holding_days", 21)

        # Parse shortlist from the structured DECISION block
        shortlist = self._parse_shortlist_from_decision(decision_text)
        if not shortlist:
            # Fallback: try to find any ticker-like codes in the text
            shortlist = re.findall(
                r'\b([A-Z0-9]+\.(?:SS|SZ|HK|T|L|NS|BO|AX|TO))\b',
                decision_text,
            )

        # If we still can't extract tickers, skip reflection — can't
        # measure outcomes without knowing which stocks were picked.
        if not shortlist:
            logger.warning(
                "Cannot resolve sector pending for %s on %s: "
                "no ticker codes in decision text.",
                board_name, trade_date,
            )
            return None

        # Fetch outcomes for each stock (reuse _fetch_returns).  Use the
        # SAME holding window as the board index so stock vs sector returns
        # are comparable in the reflection prompt.
        stock_outcomes = []
        for ticker in shortlist:
            benchmark = self._resolve_benchmark(ticker)
            raw, alpha, days = self._fetch_returns(
                ticker, trade_date, holding_days=holding_days,
                benchmark=benchmark,
            )
            stock_outcomes.append({"ticker": ticker, "raw": raw, "alpha": alpha})

        # Fetch board index return
        board_return = self._fetch_board_return(
            board_name, trade_date, region=region,
            classification=classification,
            holding_days=holding_days,
        )

        if board_return is None:
            # Can't reflect without the sector-level return — skip,
            # will retry on the next scan.
            return None

        # Benchmark for alpha on the board itself
        board_benchmark = self._resolve_benchmark(
            shortlist[0] if shortlist else "SPY"
        )
        bench_ret = None
        try:
            bench_hist = yf.Ticker(board_benchmark).history(
                start=trade_date,
                end=(datetime.strptime(trade_date, "%Y-%m-%d")
                     + timedelta(days=self.config.get("sector_scan_holding_days", 21) + 7))
                     .strftime("%Y-%m-%d"),
            )
            if len(bench_hist) >= 2:
                actual = min(
                    self.config.get("sector_scan_holding_days", 21),
                    len(bench_hist) - 1,
                )
                bench_ret = float(
                    (bench_hist["Close"].iloc[actual] - bench_hist["Close"].iloc[0])
                    / bench_hist["Close"].iloc[0]
                )
        except Exception:
            pass

        reflection = self.reflector.reflect_on_sector_scan(
            decision_text=decision_text,
            board_return=board_return,
            benchmark_return=bench_ret,
            stock_outcomes=stock_outcomes,
            benchmark_name=board_benchmark,
        )

        return {
            "trade_date": trade_date,
            "ticker": f"sector:{board_name}",
            "raw_return": board_return,
            "alpha_return": (board_return - bench_ret) if bench_ret is not None else 0.0,
            "holding_days": self.config.get("sector_scan_holding_days", 21),
            "reflection": reflection,
        }

    def _format_sector_reflections(self, reflections: list[dict]) -> str | None:
        """Format resolved sector reflections for injection into Phase 4 prompt."""
        if not reflections:
            return None
        parts = []
        for r in reflections:
            raw_str = f"{r.get('raw_return', 0):+.1%}" if r.get('raw_return') is not None else "n/a"
            alpha_str = f"{r.get('alpha_return', 0):+.1%}" if r.get('alpha_return') is not None else "n/a"
            parts.append(
                f"### Sector Scan [{r['trade_date']}]\n"
                f"Sector return: {raw_str}, Alpha: {alpha_str}\n\n"
                f"{r.get('reflection', '')}"
            )
        return "\n\n".join(parts)

    def _resolve_pending_entries(self, ticker: str) -> None:
        """Resolve pending log entries for ticker at the start of a new run.

        Fetches returns for each same-ticker pending entry, generates reflections,
        then writes all updates in a single atomic batch write to avoid redundant I/O.
        Skips entries whose price data is not yet available (too recent or delisted).

        Trade-off: only same-ticker entries are resolved per run.  Entries for
        other tickers accumulate until that ticker is run again.
        """
        pending = [e for e in self.memory_log.get_pending_entries() if e["ticker"] == ticker]
        if not pending:
            return

        benchmark = self._resolve_benchmark(ticker)
        updates = []
        for entry in pending:
            raw, alpha, days = self._fetch_returns(
                ticker, entry["date"], benchmark=benchmark,
            )
            if raw is None:
                continue  # price not available yet — try again next run
            reflection = self.reflector.reflect_on_final_decision(
                final_decision=entry.get("decision", ""),
                raw_return=raw,
                alpha_return=alpha,
                benchmark_name=benchmark,
            )
            updates.append({
                "ticker": ticker,
                "trade_date": entry["date"],
                "raw_return": raw,
                "alpha_return": alpha,
                "holding_days": days,
                "reflection": reflection,
            })

        if updates:
            self.memory_log.batch_update_with_outcomes(updates)

    def _resolve_sector_pending(self, board_name: str) -> str | None:
        """Resolve pending sector scan entries for *board_name*."""
        pending = [
            e for e in self.memory_log.get_pending_entries()
            if e["ticker"] == f"sector:{board_name}"
        ]
        if not pending:
            return None

        updates = []
        for entry in pending:
            try:
                outcome = self._reflect_on_sector_decision(entry)
                if outcome is not None:
                    updates.append(outcome)
            except Exception as exc:
                logger.warning(
                    "Skipping sector reflection for %s on %s: %s",
                    board_name, entry.get("date", "?"), exc,
                )
                continue

        if updates:
            try:
                self.memory_log.batch_update_with_outcomes(updates)
            except Exception as exc:
                logger.warning(
                    "Failed to write sector reflection updates for %s: %s",
                    board_name, exc,
                )

        return self._format_sector_reflections(updates)

    def resolve_instrument_context(self, ticker: str, asset_type: str = "stock") -> str:
        """Resolve ticker identity once and return the full instrument context.

        Deterministic yfinance lookup (cached, fail-open) injected into a
        context string so every agent anchors to the real company instead of
        hallucinating one from the price chart (#814). Both the propagate()
        path and the CLI call this so the resolved identity reaches the whole
        graph regardless of entry point.
        """
        identity = resolve_instrument_identity(ticker)
        return build_instrument_context(ticker, asset_type, identity)

    def propagate(self, company_name, trade_date, asset_type: str = "stock"):
        """Run the trading agents graph for a company on a specific date.

        ``asset_type`` selects between the stock pipeline (default) and the
        crypto pipeline (``"crypto"``) shipped in #567 — the CLI auto-detects
        from the ticker; programmatic callers pass it explicitly. When
        ``checkpoint_enabled`` is set in config, the graph is recompiled with
        a per-ticker SqliteSaver so a crashed run can resume from the last
        successful node on a subsequent invocation with the same ticker+date.
        """
        self.ticker = company_name

        # Resolve any pending memory-log entries for this ticker before the pipeline runs.
        self._resolve_pending_entries(company_name)

        # Pre-flight data check: abort honestly if a selected hard-data
        # analyst (market/fundamentals) would receive no data at all.
        if asset_type == "stock":
            self.preflight_data_check(company_name, trade_date)

        # Recompile with a checkpointer if the user opted in.
        if self.config.get("checkpoint_enabled"):
            self._checkpointer_ctx = get_checkpointer(
                self.config["data_cache_dir"], company_name
            )
            saver = self._checkpointer_ctx.__enter__()
            self.graph = self.workflow.compile(checkpointer=saver)

            step = checkpoint_step(
                self.config["data_cache_dir"], company_name, str(trade_date)
            )
            if step is not None:
                logger.info(
                    "Resuming from step %d for %s on %s", step, company_name, trade_date
                )
            else:
                logger.info("Starting fresh for %s on %s", company_name, trade_date)

        try:
            return self._run_graph(company_name, trade_date, asset_type=asset_type)
        finally:
            if self._checkpointer_ctx is not None:
                self._checkpointer_ctx.__exit__(None, None, None)
                self._checkpointer_ctx = None
                self.graph = self.workflow.compile()

    def _run_graph(self, company_name, trade_date, asset_type: str = "stock"):
        """Execute the graph and write the resulting state to disk and memory log."""
        # Initialize state — inject memory log context for PM and the
        # deterministically resolved instrument identity for all agents.
        past_context = self.memory_log.get_past_context(company_name)
        instrument_context = self.resolve_instrument_context(company_name, asset_type)
        init_agent_state = self.propagator.create_initial_state(
            company_name,
            trade_date,
            asset_type=asset_type,
            past_context=past_context,
            instrument_context=instrument_context,
        )
        args = self.propagator.get_graph_args()

        # Inject thread_id so same ticker+date resumes, different date starts fresh.
        if self.config.get("checkpoint_enabled"):
            tid = thread_id(company_name, str(trade_date))
            args.setdefault("config", {}).setdefault("configurable", {})["thread_id"] = tid

        if self.debug:
            trace = []
            for chunk in self.graph.stream(init_agent_state, **args):
                if len(chunk["messages"]) == 0:
                    pass
                else:
                    chunk["messages"][-1].pretty_print()
                    trace.append(chunk)
            # Streamed chunks are per-node deltas. Merge them so the returned
            # state matches what graph.invoke() yields in the non-debug path.
            final_state = {}
            for chunk in trace:
                final_state.update(chunk)
        else:
            final_state = self.graph.invoke(init_agent_state, **args)

        # Store current state for reflection.
        self.curr_state = final_state

        # Log state to disk.
        self._log_state(trade_date, final_state)

        # Store decision for deferred reflection on the next same-ticker run.
        self.memory_log.store_decision(
            ticker=company_name,
            trade_date=trade_date,
            final_trade_decision=final_state["final_trade_decision"],
        )

        # Clear checkpoint on successful completion to avoid stale state.
        if self.config.get("checkpoint_enabled"):
            clear_checkpoint(
                self.config["data_cache_dir"], company_name, str(trade_date)
            )

        return final_state, self.process_signal(final_state["final_trade_decision"])

    def _extract_shortlist(
        self, screening_report: str, board_name: str, region: str,
        classification: str,
    ) -> tuple[list[str], list[str], str]:
        """Post-process the free-text screening report into structured data.

        Uses ``ScreeningResult`` structured output to extract ticker
        codes, company names, rationale, and sector outlook.  Falls
        back to a regex parse of the report text when structured output
        is unavailable or fails — never makes more than one LLM call.
        """
        import re

        from tradingagents.agents.schemas import ScreeningResult
        from tradingagents.agents.utils.structured import bind_structured

        prompt = (
            f"You just wrote this screening report for the '{board_name}' sector "
            f"(region: {region}, classification: {classification}).\n\n"
            f"=== SCREENING REPORT ===\n{screening_report}\n=== END ===\n\n"
            "Extract the structured information: the shortlisted ticker symbols "
            "(with exchange suffix), their company names, the screening rationale, "
            "and the sector outlook. Every ticker must appear in the report above."
        )
        structured_llm = bind_structured(
            self.quick_thinking_llm, ScreeningResult, "Screening Agent"
        )

        # Single structured call → Pydantic object with the shortlist fields.
        if structured_llm is not None:
            try:
                result: ScreeningResult = structured_llm.invoke(prompt)
                return (
                    result.shortlist,
                    result.shortlist_names,
                    result.screening_rationale,
                )
            except Exception as exc:
                logger.warning(
                    "Failed to extract structured shortlist: %s; "
                    "falling back to regex parse of the report.", exc,
                )

        # Free-text fallback: pull ticker-like tokens (with or without a
        # Yahoo exchange suffix) straight out of the screening report.
        text = screening_report or ""
        tickers = re.findall(
            r'\b(\d{6}\.(?:SS|SZ|BJ)|[A-Z]{1,5}\.?(?:HK|T|L|NS|BO)|\d{6})\b',
            text,
        )
        seen: set[str] = set()
        deduped = [t for t in tickers if not (t in seen or seen.add(t))]
        return deduped[:5], [], ""


    def sector_scan(
        self,
        board_name: str,
        trade_date: str,
        region: str = "CN",
        classification: str = "industry",
        top_n: int = 5,
        run_deep: bool = True,
    ) -> dict:
        """Run a sector / board deep scan.

        Args:
            board_name: Board name, e.g. ``"半导体"`` (CN) or ``"technology"`` (US).
            trade_date: Trading date YYYY-MM-DD.
            region: ``"CN"`` uses akshare / Eastmoney boards;
                    ``"US"`` uses yfinance GICS sectors.
            classification: Board classification — ``"industry"``,
                            ``"concept"``, or (v2) ``"sw"``.
            top_n: Number of shortlisted stocks to deep-analyze in Phase 3.
            run_deep: If ``False``, skip Phase 3-4 and return the sector
                      overview + shortlist only.

        Returns:
            dict with keys: ``sector_overview_report``, ``shortlist``,
            ``shortlist_names``, ``screening_report``,
            ``comparison_report``, ``per_stock_results`` (when
            ``run_deep=True``), ``final_recommendation``.
        """
        from tradingagents.agents.analysts.sector_analyst import (
            create_comparison_analyst,
        )
        from tradingagents.dataflows.symbol_utils import cn_code_to_yahoo

        # ── Phase 0: Resolve pending sector entries from prior scans ──
        sector_past = self._resolve_sector_pending(board_name)

        # ── Phase 1-2: Sector overview + screening (LangGraph) ───────────
        init_state = {
            "messages": [("human", board_name)],
            "sector_of_interest": board_name,
            "region": region,
            "classification": classification,
            "trade_date": str(trade_date),
            "per_stock_results": [],  # empty until Phase 3
        }
        scan_result = self.sector_graph.invoke(init_state)

        # ── Reject runs with no real data ──────────────────────────────
        if not self._check_sector_data_available(scan_result):
            from tradingagents.dataflows.errors import NoMarketDataError
            raise NoMarketDataError(
                board_name,
                canonical=board_name,
                detail=(
                    f"No sector data could be retrieved for '{board_name}' "
                    f"(region={region}, classification={classification}). "
                    f"The data source may be unreachable or the board name "
                    f"may not exist. Check network connectivity and try a "
                    f"different board name or classification (e.g. "
                    f"-c concept)."
                ),
            )

        # ── Phase 2b: Extract structured shortlist from the report ──────
        screening_report = scan_result.get("screening_report", "")
        if screening_report and not scan_result.get("shortlist"):
            shortlist, names, rationale = self._extract_shortlist(
                screening_report, board_name, region, classification,
            )
            scan_result["shortlist"] = shortlist
            scan_result["shortlist_names"] = names
            if rationale:
                scan_result["screening_report"] = rationale

        if not run_deep:
            # Even in no-deep mode, persist what we have.
            self._log_sector_state(board_name, trade_date, scan_result)
            return scan_result

        # ── Phase 3: Per-stock deep analysis ────────────────────────────
        shortlist = scan_result.get("shortlist", [])
        shortlist_names = scan_result.get("shortlist_names", [])

        # Safety cap: never deep-analyse more than top_n stocks
        shortlist = shortlist[:top_n]
        shortlist_names = shortlist_names[:len(shortlist)]

        # Normalise bare CN ticker codes to Yahoo format ONCE, up front, so
        # the same canonical form is used for both propagate() and the
        # stored memory-log entry (reflection re-parses those tickers).
        if region == "CN":
            shortlist = [
                cn_code_to_yahoo(t) if "." not in t else t for t in shortlist
            ]

        per_stock = []
        for i, ticker in enumerate(shortlist):
            name = shortlist_names[i] if i < len(shortlist_names) else ""

            try:
                final_state, decision = self.propagate(
                    ticker, trade_date, asset_type="stock",
                )
                per_stock.append({
                    "ticker": ticker,
                    "name": name,
                    "rating": parse_rating(
                        final_state.get("final_trade_decision", "")
                    ),
                    "thesis": final_state.get("final_trade_decision", ""),
                    "final_decision": final_state.get("final_trade_decision", ""),
                })
            except Exception as exc:
                logger.warning(
                    "propagate() failed for %s (%s): %s; skipping",
                    ticker, name, exc,
                )
                per_stock.append({
                    "ticker": ticker,
                    "name": name,
                    "rating": "n/a",
                    "thesis": f"Analysis failed: {exc}",
                    "final_decision": "",
                })

        # ── Phase 3.5: Inject past sector reflections ──────────────────
        if sector_past is None:
            sector_past = self.memory_log.get_sector_past_context(board_name)

        # ── Phase 4: Cross-comparison (direct LLM call, not graph) ─────
        if per_stock:
            comp_agent = create_comparison_analyst(self.deep_thinking_llm)
            comp_state = {
                "sector_of_interest": board_name,
                "region": region,
                "per_stock_results": per_stock,
                "sector_past_context": sector_past or "",
            }
            comp_result = comp_agent(comp_state)
            comparison_report = comp_result.get("comparison_report", "")
        else:
            comparison_report = "No stocks were successfully deep-analyzed."

        result = {
            **scan_result,
            "per_stock_results": per_stock,
            "comparison_report": comparison_report,
        }

        # ── Persistence ────────────────────────────────────────────────
        # L1: Auto-save JSON state snapshot (unconditional)
        self._log_sector_state(board_name, trade_date, result)

        # L2: Store sector decision in memory log for future reflection.
        # Only when at least one stock produced a real rating — otherwise we'd
        # persist a garbage entry from a fully-failed Phase 3.
        if per_stock and comparison_report and any(
            s.get("rating", "n/a") != "n/a" for s in per_stock
        ):
            allocation = self._extract_allocation_from_report(comparison_report)
            self.memory_log.store_sector_decision(
                board_name=board_name,
                trade_date=trade_date,
                allocation=allocation,
                shortlist=shortlist,
                shortlist_names=shortlist_names[:len(shortlist)],
                per_stock_ratings=[s["rating"] for s in per_stock],
                sector_overview=scan_result.get("sector_overview_report", ""),
                classification=classification,
                region=region,
            )

        return result

    def stream_sector_scan(
        self,
        board_name: str,
        trade_date: str,
        region: str = "CN",
        classification: str = "industry",
        top_n: int = 5,
        run_deep: bool = True,
    ):
        """Streaming variant of :meth:`sector_scan` for the web frontend.

        Yields sector-typed event dicts (``{"type": ...}``) as the scan
        progresses through Phase 1-4.  Mirrors ``sector_scan()`` exactly —
        same data, same persistence — but emits incremental progress instead
        of returning one opaque dict.  The CLI keeps using ``sector_scan()``;
        only the web runner consumes this generator.
        """
        from tradingagents.agents.analysts.sector_analyst import (
            create_comparison_analyst,
        )
        from tradingagents.dataflows.symbol_utils import cn_code_to_yahoo

        def _ev(**kw):
            return kw

        # ── Phase 0: Resolve pending sector entries ─────────────────────
        try:
            sector_past = self._resolve_sector_pending(board_name)
        except Exception as exc:
            logger.warning("sector phase0 resolve failed: %s", exc)
            sector_past = None

        yield _ev(type="phase", phase="overview", status="in_progress")

        # ── Phase 1-2: stream the sector LangGraph ──────────────────────
        init_state = {
            "messages": [("human", board_name)],
            "sector_of_interest": board_name,
            "region": region,
            "classification": classification,
            "trade_date": str(trade_date),
            "per_stock_results": [],
        }
        scan_result: dict = {}
        args = {"stream_mode": "values"}
        try:
            for chunk in self.sector_graph.stream(init_state, **args):
                scan_result.update(chunk)
                if chunk.get("sector_overview_report"):
                    yield _ev(type="report_section", section="sector_overview",
                              content=chunk["sector_overview_report"])
                if chunk.get("screening_report"):
                    yield _ev(type="report_section", section="screening",
                              content=chunk["screening_report"])
        except Exception as exc:
            yield _ev(type="error", message=f"Sector graph failed: {exc}",
                      recoverable=False)
            return

        # Reject runs with no real data.
        if not self._check_sector_data_available(scan_result):
            yield _ev(type="error",
                      message=f"No sector data for '{board_name}' — data source unreachable or board name invalid.",
                      recoverable=False)
            return

        yield _ev(type="phase", phase="overview", status="completed")
        yield _ev(type="phase", phase="screening", status="completed")

        # ── Phase 2b: Extract structured shortlist ─────────────────────
        screening_report = scan_result.get("screening_report", "")
        if screening_report and not scan_result.get("shortlist"):
            try:
                shortlist, names, rationale = self._extract_shortlist(
                    screening_report, board_name, region, classification,
                )
                scan_result["shortlist"] = shortlist
                scan_result["shortlist_names"] = names
                if rationale:
                    scan_result["screening_report"] = rationale
            except Exception as exc:
                logger.warning("sector shortlist extract failed: %s", exc)

        shortlist = scan_result.get("shortlist", [])[:top_n]
        shortlist_names = scan_result.get("shortlist_names", [])[:len(shortlist)]
        if region == "CN":
            shortlist = [cn_code_to_yahoo(t) if "." not in t else t for t in shortlist]

        yield _ev(type="shortlist", tickers=shortlist,
                  names=shortlist_names[:len(shortlist)])

        if not run_deep:
            try:
                self._log_sector_state(board_name, trade_date, scan_result)
            except Exception as exc:
                logger.warning("sector _log_sector_state failed: %s", exc)
            yield _ev(type="final", signal="", final_state=self._sector_final_state(scan_result, [], ""))
            return

        # ── Phase 3: Per-stock deep analysis ────────────────────────────
        yield _ev(type="phase", phase="per_stock", status="in_progress")
        per_stock = []
        for i, ticker in enumerate(shortlist):
            name = shortlist_names[i] if i < len(shortlist_names) else ""
            yield _ev(type="per_stock_status", ticker=ticker, name=name,
                      status="in_progress", index=i)
            try:
                final_state, _ = self.propagate(ticker, trade_date, asset_type="stock")
                rating = parse_rating(final_state.get("final_trade_decision", ""))
                thesis = final_state.get("final_trade_decision", "")
                per_stock.append({
                    "ticker": ticker, "name": name, "rating": rating,
                    "thesis": thesis, "final_decision": thesis,
                })
                yield _ev(type="per_stock_result", ticker=ticker, name=name,
                          rating=rating, thesis=thesis, index=i)
            except Exception as exc:
                logger.warning("propagate failed for %s: %s", ticker, exc)
                per_stock.append({
                    "ticker": ticker, "name": name, "rating": "n/a",
                    "thesis": f"Analysis failed: {exc}", "final_decision": "",
                })
                yield _ev(type="per_stock_result", ticker=ticker, name=name,
                          rating="n/a", thesis=f"Analysis failed: {exc}", index=i)

        yield _ev(type="phase", phase="per_stock", status="completed")

        # ── Phase 3.5: past reflections ─────────────────────────────────
        if sector_past is None:
            try:
                sector_past = self.memory_log.get_sector_past_context(board_name)
            except Exception:
                sector_past = None

        # ── Phase 4: Cross-comparison ───────────────────────────────────
        yield _ev(type="phase", phase="comparison", status="in_progress")
        if per_stock:
            try:
                comp_agent = create_comparison_analyst(self.deep_thinking_llm)
                comp_state = {
                    "sector_of_interest": board_name,
                    "region": region,
                    "per_stock_results": per_stock,
                    "sector_past_context": sector_past or "",
                }
                comparison_report = comp_agent(comp_state).get("comparison_report", "")
            except Exception as exc:
                logger.warning("comparison agent failed: %s", exc)
                comparison_report = f"Comparison failed: {exc}"
        else:
            comparison_report = "No stocks were successfully deep-analyzed."
        yield _ev(type="report_section", section="comparison", content=comparison_report)
        yield _ev(type="phase", phase="comparison", status="completed")

        result = {**scan_result, "per_stock_results": per_stock,
                  "comparison_report": comparison_report}

        # ── Persistence (same as sector_scan) ───────────────────────────
        try:
            self._log_sector_state(board_name, trade_date, result)
        except Exception as exc:
            logger.warning("sector _log_sector_state failed: %s", exc)
        allocation = ""
        if per_stock and comparison_report and any(
            s.get("rating", "n/a") != "n/a" for s in per_stock
        ):
            try:
                allocation = self._extract_allocation_from_report(comparison_report)
                self.memory_log.store_sector_decision(
                    board_name=board_name, trade_date=trade_date,
                    allocation=allocation, shortlist=shortlist,
                    shortlist_names=shortlist_names[:len(shortlist)],
                    per_stock_ratings=[s["rating"] for s in per_stock],
                    sector_overview=scan_result.get("sector_overview_report", ""),
                    classification=classification, region=region,
                )
            except Exception as exc:
                logger.warning("sector store_decision failed: %s", exc)

        yield _ev(type="final", signal=allocation,
                  final_state=self._sector_final_state(result, per_stock, comparison_report))

    @staticmethod
    def _sector_final_state(scan_result: dict, per_stock: list, comparison: str) -> dict:
        """Build a JSON-safe final-state summary for the frontend."""
        return {
            "sector_of_interest": scan_result.get("sector_of_interest", ""),
            "trade_date": scan_result.get("trade_date", ""),
            "region": scan_result.get("region", ""),
            "classification": scan_result.get("classification", ""),
            "sector_overview_report": scan_result.get("sector_overview_report", ""),
            "screening_report": scan_result.get("screening_report", ""),
            "shortlist": scan_result.get("shortlist", []),
            "shortlist_names": scan_result.get("shortlist_names", []),
            "per_stock_results": per_stock,
            "comparison_report": comparison,
        }

    def _log_state(self, trade_date, final_state):
        """Log the final state to a JSON file."""
        self.log_states_dict[str(trade_date)] = {
            "company_of_interest": final_state["company_of_interest"],
            "trade_date": final_state["trade_date"],
            "market_report": final_state["market_report"],
            "sentiment_report": final_state["sentiment_report"],
            "news_report": final_state["news_report"],
            "fundamentals_report": final_state["fundamentals_report"],
            "investment_debate_state": {
                "bull_history": final_state["investment_debate_state"]["bull_history"],
                "bear_history": final_state["investment_debate_state"]["bear_history"],
                "history": final_state["investment_debate_state"]["history"],
                "current_response": final_state["investment_debate_state"][
                    "current_response"
                ],
                "judge_decision": final_state["investment_debate_state"][
                    "judge_decision"
                ],
            },
            "trader_investment_decision": final_state["trader_investment_plan"],
            "risk_debate_state": {
                "aggressive_history": final_state["risk_debate_state"]["aggressive_history"],
                "conservative_history": final_state["risk_debate_state"]["conservative_history"],
                "neutral_history": final_state["risk_debate_state"]["neutral_history"],
                "history": final_state["risk_debate_state"]["history"],
                "judge_decision": final_state["risk_debate_state"]["judge_decision"],
            },
            "investment_plan": final_state["investment_plan"],
            "final_trade_decision": final_state["final_trade_decision"],
        }

        # Save to file. Reject ticker values that would escape the
        # results directory when joined as a path component.
        safe_ticker = safe_ticker_component(self.ticker)
        directory = Path(self.config["results_dir"]) / safe_ticker / "TradingAgentsStrategy_logs"
        directory.mkdir(parents=True, exist_ok=True)

        log_path = directory / f"full_states_log_{trade_date}.json"
        with open(log_path, "w", encoding="utf-8") as f:
            json.dump(self.log_states_dict[str(trade_date)], f, indent=4)

    @staticmethod
    def _check_sector_data_available(scan_result: dict) -> bool:
        """Return True if at least one sector-data tool returned real data.

        Real data is identified by the formatted-report markers that the
        vendor functions use (e.g. ``# Board Constituents:``).  Tool
        responses that are error strings or ``NO_DATA_AVAILABLE`` sentinels
        do NOT count as real data.
        """
        data_markers = (
            "# Board Constituents:",
            "# Board List:",
            "# Board Index History:",
            "# Sector Fund Flow",
            "# Board Trend Proxy:",       # pywencai index-trend output
            "# Source: 同花顺",           # pywencai attribution line
        )
        messages = scan_result.get("messages", [])
        for msg in messages:
            content = getattr(msg, "content", "")
            if isinstance(content, str):
                if any(marker in content for marker in data_markers):
                    return True
        return False

    @staticmethod
    def _safe_board_dir(board_name: str) -> str:
        """Make a board name safe for use as a filesystem directory component.

        Unlike ``safe_ticker_component`` (ASCII-only ticker symbols), this
        supports Unicode board names (e.g. Chinese characters) while still
        blocking path-traversal patterns like ``../``.
        """
        safe = board_name.replace("/", "_").replace("\\", "_").replace("\0", "")
        # Prevent pure-dot names that traverse directories
        if safe and set(safe) == {"."}:
            safe = "unknown_board"
        if not safe.strip():
            safe = "unknown_board"
        return safe[:80]

    def _make_sector_state_serializable(self, result: dict) -> dict:
        """Convert a sector scan result dict to JSON-serializable form.

        Handles nested dicts, lists, and non-serializable objects by
        coercing them to strings.
        """
        serializable: dict[str, Any] = {}
        for key, value in result.items():
            if isinstance(value, (str, int, float, bool, type(None))):
                serializable[key] = value
            elif isinstance(value, list):
                clean_list = []
                for item in value:
                    if isinstance(item, (str, int, float, bool, type(None))):
                        clean_list.append(item)
                    elif isinstance(item, dict):
                        clean_list.append(self._make_sector_state_serializable(item))
                    else:
                        clean_list.append(str(item))
                serializable[key] = clean_list
            elif isinstance(value, dict):
                serializable[key] = self._make_sector_state_serializable(value)
            else:
                serializable[key] = str(value)
        return serializable

    def _log_sector_state(self, board_name: str, trade_date: str,
                          result: dict) -> None:
        """Persist a sector scan state snapshot as JSON.

        Counterpart to ``_log_state`` for single-stock runs.  Called
        unconditionally at the end of ``sector_scan()`` — no opt-in needed.
        """
        board_dir = self._safe_board_dir(board_name)
        directory = Path(self.config["results_dir"]) / board_dir / "SectorScan_logs"
        directory.mkdir(parents=True, exist_ok=True)

        log_path = directory / f"scan_state_{trade_date}.json"
        serializable = self._make_sector_state_serializable(result)
        with open(log_path, "w", encoding="utf-8") as f:
            json.dump(serializable, f, indent=4, ensure_ascii=False)

    def _extract_allocation_from_report(self, comparison_report: str) -> str:
        """Extract the sector allocation recommendation from the comparison report.

        The comparison report routinely mentions all three allocation levels
        (超配/标配/低配) while *discussing* options, so a naive keyword scan
        almost always returns the first-listed term.  Instead we look for the
        *conclusion* format the agent consistently uses: a paired
        ``中文 (English)`` such as ``低配 (Underweight)`` or ``超配 (Overweight)``,
        which only appears in the final verdict, not in the discussion prose.
        """
        cn_to_en = {"超配": "Overweight", "低配": "Underweight", "标配": "Equal-weight"}

        # 1. Paired "中文 (English)" — the verdict format.
        paired = re.search(
            r"(超配|低配|标配)\s*[（(]\s*"
            r"(Overweight|Underweight|Equal[- ]?weight)\s*[)）]",
            comparison_report,
        )
        if paired:
            return cn_to_en[paired.group(1)]

        # 2. Fallback: the explicit "配置建议" line, first term found there.
        m = re.search(r"配置建议[^\n]*", comparison_report)
        if m:
            section = m.group(0)
            for cn, en in cn_to_en.items():
                if cn in section:
                    return en

        return "Hold"

    def process_signal(self, full_signal):
        """Process a signal to extract the core decision."""
        return self.signal_processor.process_signal(full_signal)
