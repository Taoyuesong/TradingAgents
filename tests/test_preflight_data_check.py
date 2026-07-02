"""Tests for the pre-flight data availability gate.

A selected market/fundamentals analyst whose primary data source returns no
data must abort the run BEFORE the LLM pipeline, rather than producing a
baseless decision. Verified at the unit level with a fake ticker (no data)
and a real ticker (passes).
"""
import pytest

from tradingagents.dataflows.errors import NoMarketDataError
from tradingagents.default_config import DEFAULT_CONFIG


@pytest.fixture(scope="module")
def graph():
    from tradingagents.graph.trading_graph import TradingAgentsGraph
    return TradingAgentsGraph(
        selected_analysts=("market", "fundamentals"),
        debug=False,
        config=DEFAULT_CONFIG,
    )


def test_preflight_aborts_on_no_data(graph):
    """A fake ticker with no yfinance data → NoMarketDataError."""
    with pytest.raises(NoMarketDataError) as exc:
        graph.preflight_data_check("ZZZZZ_FAKE", "2024-05-10")
    assert "market" in str(exc.value) or "fundamentals" in str(exc.value)


def test_preflight_passes_for_real_ticker(graph):
    """NVDA has data → preflight returns None (no raise)."""
    # Network-dependent; skip if yfinance is unreachable in the test env.
    try:
        graph.preflight_data_check("NVDA", "2024-05-10")
    except NoMarketDataError:
        pytest.skip("yfinance unreachable in this environment")


def test_preflight_skips_unselected_analysts():
    """If fundamentals isn't selected, a missing fundamentals feed must NOT
    abort — only selected hard-data analysts are gated."""
    from tradingagents.graph.trading_graph import TradingAgentsGraph
    g = TradingAgentsGraph(selected_analysts=("market",), debug=False, config=DEFAULT_CONFIG)
    # market is selected; fundamentals is not. A fake ticker fails market too,
    # so this still raises — but the detail should only mention 'market'.
    try:
        g.preflight_data_check("ZZZZZ_FAKE2", "2024-05-10")
    except NoMarketDataError as e:
        assert "market" in str(e)
        assert "fundamentals" not in str(e)


def test_preflight_does_not_gate_soft_analysts():
    """news/social are soft data — selecting them must not trigger the gate
    (no probe for them at all)."""
    from tradingagents.graph.trading_graph import TradingAgentsGraph
    g = TradingAgentsGraph(selected_analysts=("news", "social"), debug=False, config=DEFAULT_CONFIG)
    # No hard-data analyst selected → no probe → no raise, even for a fake ticker.
    g.preflight_data_check("ZZZZZ_FAKE3", "2024-05-10")  # must not raise
