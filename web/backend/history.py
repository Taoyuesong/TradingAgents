"""Filesystem history scanner — enumerate past runs from ``results_dir``.

No database: past runs live as JSON state snapshots + Markdown reports on
disk.  This module walks the layout written by
``TradingAgentsGraph._log_state`` (single-stock) and ``_log_sector_state``
(sector).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from tradingagents.default_config import DEFAULT_CONFIG

from .schemas import HistoryRun

logger = logging.getLogger(__name__)

_SINGLE_STATE_GLOB = "*/TradingAgentsStrategy_logs/full_states_log_*.json"
_SECTOR_STATE_GLOB = "*/SectorScan_logs/scan_state_*.json"
_MAX_ENTRIES = 500


def _results_dir() -> Path:
    return Path(DEFAULT_CONFIG["results_dir"])


def list_runs() -> list[HistoryRun]:
    """List recent runs (single-stock + sector), newest-first by mtime."""
    base = _results_dir()
    runs: list[HistoryRun] = []
    if not base.exists():
        return runs

    # Single-stock
    for state_path in base.glob(_SINGLE_STATE_GLOB):
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Could not parse %s: %s", state_path, exc)
            continue
        ticker = data.get("company_of_interest") or state_path.parent.parent.name
        trade_date = data.get("trade_date") or ""
        # rating lives in the tag line of trading_memory.md, not the state log;
        # derive a best-effort signal from final_trade_decision if present.
        signal = _extract_rating(data.get("final_trade_decision", ""))
        report_dir = _find_single_report_dir(base, ticker, trade_date)
        runs.append(HistoryRun(
            kind="single", name=ticker, trade_date=trade_date,
            signal=signal, state_path=str(state_path),
            report_dir=str(report_dir) if report_dir else None,
        ))
        if len(runs) >= _MAX_ENTRIES:
            break

    # Sector
    for state_path in base.glob(_SECTOR_STATE_GLOB):
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Could not parse %s: %s", state_path, exc)
            continue
        board = data.get("sector_of_interest") or state_path.parent.parent.name
        trade_date = data.get("trade_date") or ""
        report_dir = _find_sector_report_dir(state_path.parent.parent)
        runs.append(HistoryRun(
            kind="sector", name=board, trade_date=trade_date,
            region=data.get("region"),
            classification=data.get("classification"),
            state_path=str(state_path),
            report_dir=str(report_dir) if report_dir else None,
        ))
        if len(runs) >= _MAX_ENTRIES:
            break

    runs.sort(key=lambda r: Path(r.state_path).stat().st_mtime, reverse=True)
    return runs


def get_run(state_path: str) -> dict | None:
    """Load one run's persisted state JSON.

    Raises ``ValueError`` for path-traversal attempts (so the caller can
    return 400) and returns ``None`` for a legitimately-missing file (so
    the caller returns 404).
    """
    p = Path(state_path)
    # Defense against path traversal: must be under results_dir.
    try:
        p.resolve().relative_to(_results_dir().resolve())
    except (ValueError, OSError) as exc:
        raise ValueError(f"state_path escapes results_dir: {state_path!r}") from exc
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Could not parse %s: %s", p, exc)
        return None


def _find_single_report_dir(base: Path, ticker: str, trade_date: str) -> Path | None:
    if not trade_date:
        return None
    candidate = base / _safe_component(ticker) / trade_date / "reports"
    return candidate if candidate.is_dir() else None


def _find_sector_report_dir(board_dir: Path) -> Path | None:
    reports = board_dir / "reports"
    if not reports.is_dir():
        return None
    # Pick the most recent timestamped subdir.
    subdirs = sorted(
        (d for d in reports.iterdir() if d.is_dir()),
        key=lambda d: d.name,
        reverse=True,
    )
    return subdirs[0] if subdirs else None


def _safe_component(name: str) -> str:
    return name.replace("/", "_").replace("\\", "_")[:80] or "unknown"


def _extract_rating(text: str) -> str | None:
    """Best-effort rating extraction from a final_trade_decision string."""
    if not text:
        return None
    from tradingagents.agents.utils.rating import parse_rating
    return parse_rating(text)
