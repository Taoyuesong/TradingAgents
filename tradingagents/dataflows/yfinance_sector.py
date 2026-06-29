"""yfinance vendor for sector / industry data (US / global markets).

Wraps ``yf.Sector`` and ``yf.Industry`` into the canonical
``(name, *args, **kwargs) -> str`` signature expected by
:mod:`tradingagents.dataflows.interface`.
"""

from __future__ import annotations

import logging

import pandas as pd
import yfinance as yf
from tradingagents.dataflows.errors import NoMarketDataError

logger = logging.getLogger(__name__)

# All 11 GICS sectors available in yfinance (from yfinance.const)
# plus their industry keys for board-list display.
_GICS_SECTORS = {
    "basic-materials": "Basic Materials",
    "communication-services": "Communication Services",
    "consumer-cyclical": "Consumer Cyclical",
    "consumer-defensive": "Consumer Defensive",
    "energy": "Energy",
    "financial-services": "Financial Services",
    "healthcare": "Healthcare",
    "industrials": "Industrials",
    "real-estate": "Real Estate",
    "technology": "Technology",
    "utilities": "Utilities",
}


# --- formatting helpers -------------------------------------------------------


def _format_board_list_us(classification: str) -> str:
    """Return a static listing of GICS sectors (US/global)."""
    lines = [
        f"# {classification.capitalize()} Sectors (GICS Classification)",
        f"# {len(_GICS_SECTORS)} sectors available",
        "",
    ]
    for key, name in _GICS_SECTORS.items():
        lines.append(f"  {key:30s}  {name}")
    return "\n".join(lines)


def _format_top_companies(df: pd.DataFrame, label: str) -> str:
    """Render a top-companies DataFrame to a text report.

    The yfinance ``top_companies`` DataFrame has columns:
    ``name, rating, market weight`` (indexed by symbol).

    For non-US regions the ``name`` column is often ``None`` — we note that
    in the output so the agent can follow up with per-ticker ``Ticker.info``
    lookups if needed.
    """
    if df is None or df.empty:
        return f"NO_DATA_AVAILABLE: No companies for '{label}'."

    display = df.copy()
    name_missing = display["name"].isna().sum() if "name" in display.columns else 0

    lines = [
        f"# {label} — Top Companies",
        f"# {len(df)} companies listed",
    ]
    if name_missing > 0:
        lines.append(
            f"# Note: {name_missing}/{len(df)} names are missing — "
            "use per-ticker info lookups for full names."
        )

    lines.append("")
    lines.append(display.to_string())
    return "\n".join(lines)


def _format_performing_growth(perf_df, growth_df, label: str) -> str:
    """Render top-performing and top-growth companies side-by-side."""
    parts = [f"# {label} — Top Performing & Top Growth Companies"]

    if perf_df is not None and not perf_df.empty:
        parts.append(f"\n## Top Performing ({len(perf_df)} companies)\n")
        parts.append(perf_df.to_string())

    if growth_df is not None and not growth_df.empty:
        parts.append(f"\n## Top Growth ({len(growth_df)} companies)\n")
        parts.append(growth_df.to_string())

    if (perf_df is None or perf_df.empty) and (growth_df is None or growth_df.empty):
        parts.append("\nNO_DATA_AVAILABLE: No performing/growth data for this industry.")

    return "\n".join(parts)


# --- Public vendor functions --------------------------------------------------


def get_board_components_yfinance(
    board_name: str,
    classification: str = "industry",
    region: str = "US",
) -> str:
    """Fetch sector or industry top companies from yfinance.

    ``board_name`` is a sector key (e.g. ``"technology"``) or an industry
    key (e.g. ``"semiconductors"``).

    ``classification``:
    - ``"industry"`` → yf.Sector + optionally yf.Industry if the name
       looks like a specific industry key.

    ``region``: ISO-3166 alpha-2 country code (``"US"``, ``"CN"``, …).
    """
    try:
        # Try sector first — wider coverage
        sector = yf.Sector(board_name, region=region)
        top = sector.top_companies

        # If top_companies is empty but the name looks like an industry key,
        # fall back to Industry level.
        if (top is None or top.empty):
            try:
                ind = yf.Industry(board_name, region=region)
                top = ind.top_companies
            except Exception:
                pass

        if top is None or top.empty:
            raise NoMarketDataError(
                board_name,
                canonical=board_name,
                detail=(
                    f"No top companies found for sector/industry "
                    f"'{board_name}' (region={region})."
                ),
            )
        return _format_top_companies(top, board_name)

    except NoMarketDataError:
        raise
    except Exception as exc:
        logger.warning(
            "yfinance get_board_components('%s', region=%s) failed: %s",
            board_name, region, exc,
        )
        raise


def get_board_list_yfinance(classification: str = "industry") -> str:
    """Return the list of GICS sectors (US/global).

    ``classification`` is ignored for yfinance — it always returns
    the 11 GICS sectors.
    """
    return _format_board_list_us(classification)


def get_board_index_trend_yfinance(
    board_name: str,
    period: str = "1mo",
    region: str = "US",
) -> str:
    """Fetch sector index price history via the sector's own ticker symbol.

    yfinance Sectors have a ``.symbol`` attribute (e.g. ``^YH311`` for
    Technology) that can be charted via ``Ticker.history()``.
    """
    period_map = {"5d": "5d", "1mo": "1mo", "3mo": "3mo", "6mo": "6mo", "1y": "1y"}
    yf_period = period_map.get(period, "1mo")

    try:
        sector = yf.Sector(board_name, region=region)
        sym = sector.symbol
        if not sym:
            raise NoMarketDataError(
                board_name,
                canonical=board_name,
                detail=f"No sector index symbol for '{board_name}'.",
            )

        hist = sector.ticker.history(period=yf_period)
        if hist is None or hist.empty:
            raise NoMarketDataError(
                board_name,
                canonical=board_name,
                detail=(
                    f"No price history for sector index '{sym}' "
                    f"over period '{period}'."
                ),
            )

        lines = [
            f"# Sector Index: {sector.name} ({sym})",
            f"# Period: {period}",
            f"# {len(hist)} data points",
            "",
            hist.tail(30).to_string(),
        ]
        return "\n".join(lines)

    except NoMarketDataError:
        raise
    except Exception as exc:
        logger.warning(
            "yfinance get_board_index_trend('%s', period=%s) failed: %s",
            board_name, period, exc,
        )
        raise
