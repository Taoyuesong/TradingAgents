"""LangChain ``@tool`` wrappers for sector / board scanning.

Each tool is a function decorated with ``@tool`` so LangChain's
``bind_tools`` / ToolNode can bind them to an LLM.

Region-driven vendor routing: the ``region`` parameter controls
``vendor_override`` (CN → akshare, US → yfinance) but is *not*
forwarded to the underlying vendor implementation — the vendor
already knows its region from the override.
"""

from __future__ import annotations

from typing import Annotated

from langchain_core.tools import tool
from tradingagents.dataflows.interface import (
    get_sector_vendor_for_region,
    route_to_vendor,
)


def _vendor(region: str) -> str:
    """Shortcut: vendor-override string for *region*."""
    return get_sector_vendor_for_region(region)


@tool
def get_board_components(
    board_name: Annotated[str, "板块/行业名称，如 '半导体'、'新能源汽车'、'ChatGPT概念'"],
    region: Annotated[str, "市场区域: CN (A股) / US (美股)"] = "CN",
    classification: Annotated[str, "分类体系: industry (行业板块) / concept (概念板块)"] = "industry",
) -> str:
    """获取指定板块的成分股列表，含中文名、最新价、涨跌幅、市值、PE 等指标。

    CN 区域返回东方财富行业/概念板块成分股（含完整中文名和实时指标）；
    US 区域返回 yfinance GICS 行业 top 50 公司（含分析师评级和市场权重）。
    """
    return route_to_vendor(
        "get_board_components",
        board_name,
        classification=classification,
        region=region,
        vendor_override=_vendor(region),
    )


@tool
def get_board_list(
    region: Annotated[str, "市场区域: CN / US"] = "CN",
    classification: Annotated[str, "行业(industry)/概念(concept)板块"] = "industry",
) -> str:
    """获取可用的板块/行业列表。

    CN 区域返回东方财富 ~90 个行业板块或 ~400 个概念板块；
    US 区域返回 11 个 GICS 行业板块。
    用于模糊板块名时查找精确名称。
    """
    return route_to_vendor(
        "get_board_list",
        classification=classification,
        vendor_override=_vendor(region),
    )


@tool
def get_board_index_trend(
    board_name: Annotated[str, "板块名称"],
    region: Annotated[str, "市场区域: CN / US"] = "CN",
    period: Annotated[str, "周期: 5d / 1mo / 3mo / 6mo / 1y"] = "1mo",
) -> str:
    """获取板块指数的历史走势数据（OHLCV K线）。

    用于分析板块整体趋势、近期强弱、关键技术位。
    """
    return route_to_vendor(
        "get_board_index_trend",
        board_name,
        period=period,
        region=region,
        vendor_override=_vendor(region),
    )


@tool
def get_board_fund_flow(
    region: Annotated[str, "市场区域: CN"] = "CN",
) -> str:
    """获取各板块主力资金净流向排名（仅 CN 区域）。

    用于判断资金面热度——哪些板块正在被主力资金加仓或减仓。
    """
    return route_to_vendor(
        "get_board_fund_flow",
        vendor_override=_vendor(region),
    )
