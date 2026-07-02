"""Unit tests for the sector-scan feature.

Covers the testable units flagged by review #3:
- ``cn_code_to_yahoo`` boundary cases (BSE / SH / SZ / already-suffixed / junk)
- sector vendor format helpers on empty / None DataFrames
- ``route_to_vendor`` mismatch error message (review #4 substance)
"""

import pandas as pd

from tradingagents.dataflows.akshare_sector import (
    _format_board_components,
    _format_board_history,
    _format_board_list,
    _format_fund_flow,
)
from tradingagents.dataflows.interface import route_to_vendor
from tradingagents.dataflows.symbol_utils import cn_code_to_yahoo


# ── cn_code_to_yahoo ───────────────────────────────────────────────────────


class TestCnCodeToYahoo:
    def test_shanghai_main_board(self):
        assert cn_code_to_yahoo("600519") == "600519.SS"
        assert cn_code_to_yahoo("601318") == "601318.SS"
        assert cn_code_to_yahoo("603986") == "603986.SS"
        assert cn_code_to_yahoo("605111") == "605111.SS"

    def test_shanghai_star(self):
        assert cn_code_to_yahoo("688981") == "688981.SS"
        assert cn_code_to_yahoo("688256") == "688256.SS"

    def test_shenzhen_main_and_sme(self):
        assert cn_code_to_yahoo("000001") == "000001.SZ"
        assert cn_code_to_yahoo("002415") == "002415.SZ"
        assert cn_code_to_yahoo("003816") == "003816.SZ"

    def test_chinext(self):
        assert cn_code_to_yahoo("300750") == "300750.SZ"

    def test_beijing_stock_exchange(self):
        # BSE codes — previously fell through with no suffix (review #1).
        assert cn_code_to_yahoo("830799") == "830799.BJ"
        assert cn_code_to_yahoo("870866") == "870866.BJ"
        assert cn_code_to_yahoo("889999") == "889999.BJ"
        assert cn_code_to_yahoo("430047") == "430047.BJ"
        assert cn_code_to_yahoo("920002") == "920002.BJ"

    def test_already_suffixed_unchanged(self):
        assert cn_code_to_yahoo("000001.SZ") == "000001.SZ"
        assert cn_code_to_yahoo("688981.SS") == "688981.SS"
        assert cn_code_to_yahoo("830799.BJ") == "830799.BJ"
        # US-style tickers with a dot are passed through upper-cased.
        assert cn_code_to_yahoo("brk.b") == "BRK.B"

    def test_non_cn_passed_through(self):
        assert cn_code_to_yahoo("NVDA") == "NVDA"
        assert cn_code_to_yahoo("0700.HK") == "0700.HK"

    def test_empty_and_invalid(self):
        assert cn_code_to_yahoo("") == ""
        assert cn_code_to_yahoo(None) is None  # type: ignore[arg-type]
        # 5-digit or non-numeric junk: not a bare CN code → upper-cased as-is.
        assert cn_code_to_yahoo("12345") == "12345"
        assert cn_code_to_yahoo("ABC123") == "ABC123"

    def test_whitespace_trimmed(self):
        assert cn_code_to_yahoo("  600519  ") == "600519.SS"


# ── sector format helpers on empty input ───────────────────────────────────


class TestFormatHelpersEmpty:
    def test_components_empty_df(self):
        out = _format_board_components(pd.DataFrame(), "半导体")
        assert out.startswith("NO_DATA_AVAILABLE")

    def test_components_none_df(self):
        out = _format_board_components(None, "半导体")
        assert out.startswith("NO_DATA_AVAILABLE")

    def test_board_list_empty(self):
        assert _format_board_list(pd.DataFrame(), "industry").startswith("NO_DATA_AVAILABLE")
        assert _format_board_list(None, "concept").startswith("NO_DATA_AVAILABLE")

    def test_board_history_empty(self):
        assert _format_board_history(None, "半导体", "1mo").startswith("NO_DATA_AVAILABLE")
        assert _format_board_history(pd.DataFrame(), "半导体", "1mo").startswith("NO_DATA_AVAILABLE")

    def test_fund_flow_empty(self):
        assert _format_fund_flow(None).startswith("NO_DATA_AVAILABLE")
        assert _format_fund_flow(pd.DataFrame()).startswith("NO_DATA_AVAILABLE")

    def test_components_renders_real_rows(self):
        df = pd.DataFrame(
            {"代码": ["600519"], "名称": ["贵州茅台"], "最新价": [1700.0]}
        )
        out = _format_board_components(df, "白酒")
        assert "贵州茅台" in out
        assert "600519" in out


# ── route_to_vendor mismatch (review #4 substance) ────────────────────────


class TestRouteToVendorMismatch:
    def test_fund_flow_no_yfinance_raises_value_error(self):
        # US region → yfinance, but get_board_fund_flow only has akshare/pywencai.
        # Must raise a *meaningful* ValueError, not a bare KeyError.
        try:
            route_to_vendor("get_board_fund_flow", vendor_override="yfinance")
        except ValueError as e:
            msg = str(e)
            assert "yfinance" in msg
            assert "get_board_fund_flow" in msg
            assert "Available" in msg  # lists what IS available
        else:
            raise AssertionError("expected ValueError for yfinance on fund_flow")

    def test_unknown_method_raises(self):
        try:
            route_to_vendor("no_such_method")
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError for unknown method")
