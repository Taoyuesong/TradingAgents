"""akshare vendor for sector / industry / concept board data (CN / A-share market).

Wraps akshare's `stock_board_*_em` family of functions — which fetch data
from Eastmoney (东方财富) — into the canonical ``(name, *args, **kwargs)
-> str`` signature expected by :mod:`tradingagents.dataflows.interface`.

Import is deferred so the module is importable even when akshare is not
installed; ``route_to_vendor`` surfaces a clear ``VendorNotConfiguredError``
when akshare is needed but missing.
"""

from __future__ import annotations

import logging
from typing import Any

import pandas as pd
from tradingagents.dataflows.errors import (
    NoMarketDataError,
    VendorNotConfiguredError,
)

logger = logging.getLogger(__name__)

# --- optional-import helper ---------------------------------------------------


def _get_ak() -> Any:
    """Return the `akshare` module or raise a user-friendly error."""
    try:
        import akshare as ak

        return ak
    except ImportError:
        raise VendorNotConfiguredError(
            "akshare is not installed. Install it with: "
            "pip install 'tradingagents[cn]'  or  uv pip install '.[cn]'"
        )


# --- formatting helpers -------------------------------------------------------


def _format_board_list(df: pd.DataFrame, classification: str) -> str:
    """Render an akshare board-name list to a compact text report."""
    if df is None or df.empty:
        return "NO_DATA_AVAILABLE: No board list returned from data source."

    if classification == "concept":
        cols_map = {
            "板块名称": "name",
            "板块代码": "code",
            "涨跌幅": "change_pct",
            "领涨股": "top_stock",
        }
    else:
        cols_map = {
            "板块名称": "name",
            "板块代码": "code",
            "涨跌幅": "change_pct",
            "总市值": "market_cap",
            "领涨股": "top_stock",
        }

    # Find matching columns (akshare column names may vary across versions)
    selected: dict[str, str] = {}
    for cn_name, en_name in cols_map.items():
        if cn_name in df.columns:
            selected[cn_name] = en_name
        elif en_name in df.columns:
            selected[en_name] = en_name

    display = df[list(selected.keys())].copy()
    display.columns = list(selected.values())

    lines = [
        f"# {classification.capitalize()} Board List",
        f"# Total: {len(df)} boards",
        "",
        display.to_string(index=False),
    ]
    return "\n".join(lines)


def _format_board_components(df: pd.DataFrame, board_name: str) -> str:
    """Render akshare board-constituent DataFrame to a text report.

    The DataFrame returned by ``stock_board_*_cons_em`` typically includes:
    代码, 名称, 最新价, 涨跌幅, 涨跌额, 成交量, 成交额, 振幅, 最高, 最低,
    今开, 昨收, 量比, 换手率, 市盈率-动态, 市净率, 总市值, 流通市值, ...
    """
    if df is None or df.empty:
        return f"NO_DATA_AVAILABLE: No constituent data for board '{board_name}'."

    # Select key columns for the agent (try both Chinese & English names)
    key_cols_cn = [
        "代码", "名称", "最新价", "涨跌幅", "涨跌额",
        "成交量", "成交额", "换手率", "市盈率-动态", "市净率",
        "总市值", "流通市值",
    ]
    display_cols = [c for c in key_cols_cn if c in df.columns]

    if not display_cols:
        # Fallback: use all columns
        display_cols = list(df.columns)

    display = df[display_cols].copy()

    lines = [
        f"# Board Constituents: {board_name}",
        f"# {len(df)} stocks",
        "",
        display.to_string(index=False),
    ]
    return "\n".join(lines)


def _format_board_history(df: pd.DataFrame, board_name: str,
                          period: str) -> str:
    """Render board index history to a text table."""
    if df is None or df.empty:
        return (
            f"NO_DATA_AVAILABLE: No index history for '{board_name}' "
            f"over period '{period}'."
        )

    lines = [
        f"# Board Index History: {board_name} ({period})",
        f"# {len(df)} data points",
        "",
        df.tail(30).to_string(),  # Last 30 points max to avoid token bloat
    ]
    return "\n".join(lines)


def _format_fund_flow(df: pd.DataFrame) -> str:
    """Render sector fund-flow ranking to text."""
    if df is None or df.empty:
        return "NO_DATA_AVAILABLE: No fund flow data."

    lines = [
        "# Sector Fund Flow (主力资金净流向排名)",
        f"# {len(df)} sectors",
        "",
        df.head(20).to_string(index=False),
    ]
    return "\n".join(lines)


# --- Public vendor functions (called via route_to_vendor) ---------------------


def get_board_components_akshare(
    board_name: str,
    classification: str = "industry",
    **kwargs,  # absorb region / extra params from route_to_vendor
) -> str:
    """Fetch constituent stocks for a CN industry or concept board.

    ``board_name`` is a Chinese board name like ``"半导体"`` or
    ``"ChatGPT概念"`` (exact match to akshare's naming).

    ``classification`` selects the akshare function:
    ``"industry"`` → ``ak.stock_board_industry_cons_em()``
    ``"concept"``  → ``ak.stock_board_concept_cons_em()``
    """
    ak = _get_ak()
    try:
        if classification == "concept":
            df = ak.stock_board_concept_cons_em(symbol=board_name)
        else:
            df = ak.stock_board_industry_cons_em(symbol=board_name)

        if df is None or df.empty:
            raise NoMarketDataError(
                board_name,
                canonical=board_name,
                detail=f"No constituent data returned for board '{board_name}'.",
            )
        return _format_board_components(df, board_name)

    except NoMarketDataError:
        raise
    except Exception as exc:
        logger.warning(
            "akshare get_board_components('%s', cls=%s) failed: %s",
            board_name, classification, exc,
        )
        raise


def get_board_list_akshare(classification: str = "industry", **kwargs) -> str:
    """Fetch the list of available CN industry or concept boards.

    ``"industry"`` → ~90 东方财富行业板块
    ``"concept"``  → ~400 东方财富概念板块
    """
    ak = _get_ak()
    try:
        if classification == "concept":
            df = ak.stock_board_concept_name_em()
        else:
            df = ak.stock_board_industry_name_em()

        if df is None or df.empty:
            raise NoMarketDataError(
                classification,
                canonical=classification,
                detail=f"No board list returned for classification '{classification}'.",
            )
        return _format_board_list(df, classification)

    except NoMarketDataError:
        raise
    except Exception as exc:
        logger.warning("akshare get_board_list(cls=%s) failed: %s", classification, exc)
        raise


def get_board_index_trend_akshare(
    board_name: str,
    period: str = "1mo",
    **kwargs,  # absorb region / extra params from route_to_vendor
) -> str:
    """Fetch board index OHLCV history.

    ``period`` is mapped to a lookback in days:
    ``"5d"``, ``"1mo"``, ``"3mo"``, ``"6mo"``, ``"1y"``.
    """
    ak = _get_ak()
    period_days = {"5d": 5, "1mo": 30, "3mo": 90, "6mo": 180, "1y": 365}
    days = period_days.get(period, 30)

    try:
        # akshare's stock_board_industry_hist_em returns K-line data.
        # period="日k" (not "daily"), dates in YYYYMMDD format.
        start = pd.Timestamp.today() - pd.Timedelta(days=days)
        end = pd.Timestamp.today()
        df = ak.stock_board_industry_hist_em(
            symbol=board_name,
            start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
            period="日k",
            adjust="qfq",  # 前复权
        )

        if df is None or df.empty:
            raise NoMarketDataError(
                board_name,
                canonical=board_name,
                detail=f"No index history for '{board_name}' over period '{period}'.",
            )
        return _format_board_history(df, board_name, period)

    except NoMarketDataError:
        raise
    except Exception as exc:
        logger.warning(
            "akshare get_board_index_trend('%s', period=%s) failed: %s",
            board_name, period, exc,
        )
        raise


def get_board_fund_flow_akshare(**kwargs) -> str:
    """Fetch sector-level main capital flow ranking (主力资金净流向)."""
    ak = _get_ak()
    try:
        df = ak.stock_sector_fund_flow_rank(indicator="今日", sector_type="行业资金流")
        if df is None or df.empty:
            raise NoMarketDataError(
                "fund_flow",
                canonical="fund_flow",
                detail="No fund flow ranking data available.",
            )
        return _format_fund_flow(df)

    except NoMarketDataError:
        raise
    except Exception as exc:
        logger.warning("akshare get_board_fund_flow failed: %s", exc)
        raise
