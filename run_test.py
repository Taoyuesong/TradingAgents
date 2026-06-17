#!/usr/bin/env python
"""TradingAgents 测试脚本 — 支持美股/A股/港股/加密货币."""
import sys
from tradingagents.graph.trading_graph import TradingAgentsGraph
from tradingagents.default_config import DEFAULT_CONFIG

# ====== 在这里改参数 ======
TICKER = "NVDA"           # 改成你想分析的：600036.SS / 0700.HK / BTC-USD ...
DATE   = "2026-01-15"

# 跳过某些分析师？（不需要就留 ("market", "social", "news", "fundamentals")）
ANALYSTS = ("market", "social", "news", "fundamentals")
# ==========================

config = DEFAULT_CONFIG.copy()
config["llm_provider"] = "deepseek"
config["deep_think_llm"] = "deepseek-v4-pro"
config["quick_think_llm"] = "deepseek-v4-flash"
config["max_debate_rounds"] = 1
config["output_language"] = "Chinese"

print(f"🔍 正在分析: {TICKER}")
print(f"   日期: {DATE}")
print(f"   分析师: {', '.join(ANALYSTS)}")
print()

ta = TradingAgentsGraph(debug=True, config=config, selected_analysts=ANALYSTS)
_, decision = ta.propagate(TICKER, DATE)

print("\n" + "=" * 60)
print(f"📊 最终决策 — {TICKER}: {decision}")
print("=" * 60)
