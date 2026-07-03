"""pywencai (i问财 / 同花顺) vendor for CN sector / board data.

Wraps pywencai's natural-language query engine to fetch constituent stocks
for CN industry and concept boards.  pywencai queries 10jqka.com.cn
(同花顺) and is independent of eastmoney's push2 CDN, so it serves as a
reliable fallback when akshare is unreachable in certain network
environments (e.g. WSL).

Each vendor function returns a formatted text report.  Import is deferred
so the module is importable even when pywencai is not installed.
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

def _get_pywencai() -> Any:
    """Return the ``pywencai`` module or raise a user-friendly error."""
    try:
        import pywencai

        return pywencai
    except ImportError:
        raise VendorNotConfiguredError(
            "pywencai is not installed. Install it with: "
            "pip install 'tradingagents[cn]'  or  uv pip install '.[cn]'"
        )


def _wencai_query(query: str, query_type: str = "stock",
                   perpage: int = 500, timeout: float = 30.0) -> Any:
    """Call pywencai with a timeout to prevent indefinite hangs.

    pywencai spawns node.js subprocesses that talk to 同花顺.  When
    the 10jqka.com.cn backend is unreachable (common in WSL), these
    processes can hang for minutes.  A ``concurrent.futures`` timeout
    kills the blocking call and raises ``TimeoutError``, which the
    caller converts to ``NoMarketDataError``.
    """
    import concurrent.futures
    wencai = _get_pywencai()

    def _call():
        return wencai.get(query=query, query_type=query_type,
                           perpage=perpage, loop=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_call)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            raise NoMarketDataError(
                query,
                canonical=query,
                detail=(
                    f"pywencai timed out after {timeout:.0f}s for "
                    f"'{query}'. The 同花顺 backend may be unreachable."
                ),
            )


# --- formatting helpers -------------------------------------------------------

# Well-known CN industry boards (东方财富 classification).
# pywencai doesn't expose a machine-readable board list, so we fall
# back to this static catalogue when enumeration is requested.
_KNOWN_INDUSTRY_BOARDS = [
    "半导体", "新能源汽车", "光伏设备", "锂电池", "人工智能",
    "医疗器械", "创新药", "白酒", "食品饮料", "家用电器",
    "房地产", "银行", "证券", "保险", "煤炭开采",
    "石油石化", "国防军工", "计算机应用", "通信设备", "消费电子",
    "电力", "钢铁", "有色金属", "建筑材料", "化工",
    "农林牧渔", "纺织服装", "交通运输", "环保工程", "公用事业",
]

_KNOWN_CONCEPT_BOARDS = [
    "商业航天", "低空经济", "人工智能", "CPO", "算力",
    "数据要素", "信创", "工业母机", "机器人", "新型工业化",
    "鸿蒙", "ChatGPT", "AIGC", "Web3.0", "元宇宙",
    "东数西算", "一体化压铸", "复合集流体", "钙钛矿电池", "固态电池",
    "Chiplet", "存储芯片", "先进封装", "汽车芯片", "IGBT",
    "光伏", "风电", "储能", "氢能源", "超超临界发电",
    "新冠特效药", "阿尔茨海默", "减肥药", "合成生物", "基因编辑",
    "数字货币", "跨境支付", "金融科技", "预制菜", "免税概念",
    "一带一路", "国企改革", "中特估", "专精特新", "注册制次新股",
]

# Translation table: classification → query suffix + known list
_BOARD_META = {
    "industry": {
        "suffix": "行业板块",
        "known": _KNOWN_INDUSTRY_BOARDS,
        "hint": "90 个东方财富行业板块",
    },
    "concept": {
        "suffix": "概念板块",
        "known": _KNOWN_CONCEPT_BOARDS,
        "hint": "400+ 个东方财富概念板块",
    },
}


def _format_board_components(df: pd.DataFrame, board_name: str,
                              board_type: str) -> str:
    """Render pywencai constituent-stock DataFrame as a text report.

    pywencai's stock query returns a wide DataFrame with columns like
    股票代码, 股票简称, 最新价, 最新涨跌幅, 市盈率(pe), 总市值, etc.
    """
    if df is None or df.empty:
        return f"NO_DATA_AVAILABLE: No constituent data for {board_type} '{board_name}'."

    # Select the most informative columns
    col_map: dict[str, str] = {}
    candidate_cols = [
        ("股票代码", "code"),
        ("股票简称", "name"),
        ("最新价", "price"),
        ("最新涨跌幅", "change_pct"),
        ("市盈率(pe)[20260629]", "PE"),
        ("总市值[20260629]", "market_cap"),
        ("所属同花顺行业", "sector"),
        ("所属概念", "concepts"),
        ("最新dde大单净额", "dde_net"),
        ("总股本[20260629]", "shares"),
        ("a股市值(不含限售股)[20260629]", "free_float_cap"),
    ]

    selected: dict[str, str] = {}
    for cn_name, en_name in candidate_cols:
        # pywencai sometimes returns date-suffixed column names like
        # "市盈率(pe)[20260629]" — do prefix matching.
        for col in df.columns:
            if col.startswith(cn_name) and col == cn_name:
                selected[col] = en_name
                break
            elif col.startswith(cn_name):
                selected[col] = en_name
                break

    # Always include code + name
    for must_have in ("股票代码", "股票简称"):
        if must_have not in selected:
            selected[must_have] = must_have

    display = df[list(selected.keys())].copy()
    display.columns = list(selected.values())

    lines = [
        f"# Board Constituents: {board_name} ({board_type})",
        f"# {len(df)} stocks",
        f"# Source: 同花顺 i问财 (pywencai)",
        "",
        display.to_string(index=False),
    ]
    return "\n".join(lines)


def _format_board_list(classification: str, boards: list[str]) -> str:
    """Render a known board-name list as a text reference."""
    meta = _BOARD_META.get(classification, {})
    suffix = meta.get("suffix", "板块")
    hint = meta.get("hint", "")

    lines = [
        f"# {classification.capitalize()} Board List",
        f"# {suffix}: ~{len(boards)} commonly referenced names ({hint})",
        f"# Source: 同花顺 i问财 (pywencai) — enumeration from static catalogue",
        "",
        "To get constituent data for a specific board, call "
        "get_board_components(board_name, classification=...) — "
        "pywencai supports arbitrary board name queries.",
        "",
    ]
    for i, name in enumerate(boards, start=1):
        lines.append(f"  {i:3d}. {name}")
    return "\n".join(lines)


# --- Public vendor functions --------------------------------------------------


def get_board_components_pywencai(
    board_name: str,
    classification: str = "industry",
    **kwargs,  # absorb region / extra params from route_to_vendor
) -> str:
    """Fetch constituent stocks for a CN board via pywencai / i问财."""
    meta = _BOARD_META.get(classification, _BOARD_META["industry"])
    suffix = meta["suffix"]

    query = f"{board_name}{suffix}成分股"
    try:
        result = _wencai_query(query, query_type="stock")

        if result is None:
            raise NoMarketDataError(
                board_name,
                canonical=board_name,
                detail=f"pywencai returned no data for query '{query}'.",
            )

        if isinstance(result, dict):
            # pywencai sometimes wraps the result in a dict; look for the
            # first DataFrame value.
            df = None
            for v in result.values():
                if isinstance(v, pd.DataFrame) and not v.empty:
                    df = v
                    break
            if df is None:
                raise NoMarketDataError(
                    board_name,
                    canonical=board_name,
                    detail=f"pywencai returned no tabular data for '{query}'.",
                )
        elif isinstance(result, pd.DataFrame):
            df = result
        else:
            raise NoMarketDataError(
                board_name,
                canonical=board_name,
                detail=f"Unexpected pywencai result type: {type(result).__name__}.",
            )

        if df.empty:
            raise NoMarketDataError(
                board_name,
                canonical=board_name,
                detail=f"No constituent data for board '{board_name}'.",
            )

        return _format_board_components(df, board_name, suffix)

    except NoMarketDataError:
        raise
    except VendorNotConfiguredError:
        raise
    except Exception as exc:
        logger.warning(
            "pywencai get_board_components('%s', cls=%s) failed: %s",
            board_name, classification, exc,
        )
        raise


def get_board_list_pywencai(classification: str = "industry", **kwargs) -> str:
    """Return a reference list of CN board names.

    pywencai's natural-language interface doesn't expose a machine-readable
    board enumeration endpoint.  We return a static catalogue of commonly
    referenced board names instead, which covers the vast majority of
    user queries.
    """
    meta = _BOARD_META.get(classification, _BOARD_META["industry"])
    known = meta["known"]
    if not known:
        raise NoMarketDataError(
            classification,
            canonical=classification,
            detail=f"No known board list for classification '{classification}'.",
        )
    return _format_board_list(classification, known)


def get_board_index_trend_pywencai(
    board_name: str,
    period: str = "1mo",
    **kwargs,
) -> str:
    """Provide board-level trend approximation from pywencai constituent data."""
    query = f"{board_name}板块成分股"
    try:
        result = _wencai_query(query, query_type="stock")
        df = _extract_df(result)

        if df is None or df.empty:
            raise NoMarketDataError(
                board_name,
                canonical=board_name,
                detail=f"No constituent data for board '{board_name}'.",
            )

        # Sort by market cap (or DDE net if available) to get the leaders
        mc_col = _find_col(df, "总市值")
        dde_col = _find_col(df, "最新dde大单净额")
        price_col = _find_col(df, "最新价")
        chg_col = _find_col(df, "最新涨跌幅")

        if mc_col:
            df = df.sort_values(mc_col, ascending=False, na_position="last")

        top = df.head(20)
        display_cols = {}
        for col_name, label in [
            ("股票代码", "code"),
            ("股票简称", "name"),
            ("最新价", "price"),
            ("最新涨跌幅", "change%"),
        ]:
            c = _find_col(top, col_name)
            if c:
                display_cols[c] = label
        if mc_col:
            display_cols[mc_col] = "market_cap"
        if dde_col:
            display_cols[dde_col] = "dde_net"

        display = top[list(display_cols.keys())].copy()
        display.columns = list(display_cols.values())

        lines = [
            f"# Board Trend Proxy: {board_name}",
            f"# Top 20 constituents by market cap — use price & change% to",
            f"# infer the board's near-term direction.",
            f"# Source: 同花顺 i问财 (pywencai)",
            "",
            display.to_string(index=False),
        ]
        return "\n".join(lines)

    except NoMarketDataError:
        raise
    except Exception as exc:
        logger.warning(
            "pywencai get_board_index_trend('%s', period=%s) failed: %s",
            board_name, period, exc,
        )
        raise


def get_board_fund_flow_pywencai(**kwargs) -> str:
    """Return a capital-flow view via DDE net institutional order ranking."""
    try:
        result = _wencai_query("大单净额排名前50 股票", query_type="stock")
        df = _extract_df(result)

        if df is None or df.empty:
            raise NoMarketDataError(
                "fund_flow",
                canonical="fund_flow",
                detail="No DDE fund flow ranking data available.",
            )

        # Select relevant columns
        display_cols = {}
        for col_name, label in [
            ("股票代码", "code"),
            ("股票简称", "name"),
            ("最新dde大单净额", "dde_net"),
            ("最新涨跌幅", "change%"),
            ("所属同花顺行业", "sector"),
        ]:
            c = _find_col(df, col_name)
            if c:
                display_cols[c] = label

        if not display_cols:
            display_cols = {c: c for c in df.columns[:6]}

        display = df[list(display_cols.keys())].copy()
        display.columns = list(display_cols.values())

        lines = [
            "# Sector Fund Flow (DDE 大单净额排名 TOP 50)",
            "# The 'sector' column shows each stock's industry — use it to",
            "# identify which sectors are attracting institutional capital.",
            "# Source: 同花顺 i问财 (pywencai)",
            "",
            display.to_string(index=False),
        ]
        return "\n".join(lines)

    except NoMarketDataError:
        raise
    except Exception as exc:
        logger.warning("pywencai get_board_fund_flow failed: %s", exc)
        raise


# --- Internal helpers ---------------------------------------------------------


def _extract_df(result: Any) -> pd.DataFrame | None:
    """Extract the first DataFrame from a pywencai result (which may be a
    bare DataFrame or a dict of DataFrames)."""
    if isinstance(result, pd.DataFrame):
        return result
    if isinstance(result, dict):
        for v in result.values():
            if isinstance(v, pd.DataFrame) and not v.empty:
                return v
    return None


def _find_col(df: pd.DataFrame, prefix: str) -> str | None:
    """Find a column in *df* whose name starts with *prefix*."""
    for col in df.columns:
        if col.startswith(prefix):
            return col
    return None


# --- Single-stock fundamentals (CN fallback when yfinance is sparse) --------


def get_fundamentals_pywencai(
    ticker: str,
    curr_date: str | None = None,
    **kwargs,  # absorb extra params from route_to_vendor
) -> str:
    """Fetch single-stock fundamental metrics for a CN A-share via i问财.

    A fallback for ``get_fundamentals`` when yfinance returns no fundamentals
    for A-shares (common in flaky-network environments).  pywencai queries
    同花顺 (10jqka.com.cn), independent of the eastmoney CDN.

    Only supports CN 6-digit codes (bare or with ``.SS``/``.SZ``/``.BJ``
    suffixes); raises :class:`NoMarketDataError` for non-CN tickers so the
    vendor chain can decide what to do.
    """
    # Strip Yahoo exchange suffix → bare 6-digit CN code.
    code = ticker.split(".")[0] if "." in ticker else ticker
    if not (isinstance(code, str) and code.isdigit() and len(code) == 6):
        raise NoMarketDataError(
            ticker,
            canonical=ticker,
            detail=(
                f"pywencai fundamentals only supports CN A-shares (6-digit "
                f"codes), got '{ticker}'."
            ),
        )

    query = (
        f"{code} 股票简称 最新价 市盈率 市净率 总市值 流通市值 "
        f"净资产收益率 毛利率 营业收入 同花顺行业"
    )
    try:
        result = _wencai_query(query, query_type="stock")
        df = _extract_df(result)
        if df is None or df.empty:
            raise NoMarketDataError(
                ticker,
                canonical=ticker,
                detail=f"pywencai returned no fundamentals for '{ticker}'.",
            )

        # pywencai columns are Chinese + may include date-suffixed variants;
        # keep the most informative ones, fall back to the raw frame.
        preferred = [
            "股票代码", "股票简称", "最新价", "市盈率", "市净率",
            "总市值", "流通市值", "净资产收益率", "毛利率", "营业收入",
            "所属同花顺行业",
        ]
        cols: dict[str, str] = {}
        for cn in preferred:
            c = _find_col(df, cn)
            if c:
                cols[c] = cn
        display = df[list(cols.keys())].copy() if cols else df
        if cols:
            display.columns = list(cols.values())

        lines = [
            f"# Fundamentals for {ticker}",
            f"# Source: 同花顺 i问财 (pywencai) — CN A-share fallback",
            f"# {len(df)} row(s) returned",
            "",
            display.head(5).to_string(index=False),
        ]
        return "\n".join(lines)

    except NoMarketDataError:
        raise
    except VendorNotConfiguredError:
        raise
    except Exception as exc:
        logger.warning(
            "pywencai get_fundamentals('%s') failed: %s", ticker, exc,
        )
        raise
