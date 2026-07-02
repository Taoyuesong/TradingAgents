# 板块扫描 — 持久化 & 复盘 Technical Plan

> 为板块深度扫描功能添加中间过程保存、最终结论持久化、以及延迟收益复盘能力

---

## 1. 现状分析：板块扫描 vs 单股分析

### 1.1 单股分析 `propagate()` 的持久化体系

```
单次 propagate() 调用生命周期:

  ┌─ propagate() 入口 ───────────────────────────────────────┐
  │                                                          │
  │  ① _resolve_pending_entries(ticker)     ← Phase B 执行   │
  │     读取: trading_memory.md                              │
  │     拉取: yfinance 实际价格 (raw_return / alpha_return)    │
  │     LLM: 反思此次决策是否正确                             │
  │     写入: 对 pending entry 追加 REFLECTION 块             │
  │                                                          │
  │  ② resolve_instrument_context(ticker)                     │
  │                                                          │
  │  ③ 主图执行 (15 节点)                                     │
  │     ↓                                                    │
  │  ④ _log_state(trade_date, final_state)  ← 保存中间报告    │
  │     写入: results_dir/{ticker}/TradingAgentsStrategy_logs │
  │           /full_states_log_{date}.json                    │
  │                                                          │
  │  ⑤ memory_log.store_decision(...)       ← Phase A 写入   │
  │     写入: trading_memory.md                              │
  │     格式: [{date}|{ticker}|{rating}|pending]              │
  │           DECISION: <PortfolioManager 最终决策>            │
  │                                                          │
  │  ⑥ CLI: save_report_to_disk()           ← 用户可选的保存  │
  │     写入: results_dir/{ticker}/{date}/reports/            │
  │           market.md, fundamentals.md, ...                  │
  │           complete_report.md                              │
  │                                                          │
  │  返回: (final_state, decision)                            │
  └──────────────────────────────────────────────────────────┘

下次运行同一 ticker:
  ┌─ ① _resolve_pending_entries → 复盘上次决策
  ┌─ get_past_context(ticker) → 注入历史教训到 PM prompt
```

### 1.2 板块扫描 `sector_scan()` 的当前持久化

```
sector_scan("半导体", --deep) 调用生命周期:

  Phase 1-2 (LangGraph):
    sector_graph.invoke() → sector_overview_report + screening_report
    → ❌ 没有保存任何东西

  Phase 3 (Python 循环):
    propagate(ticker, ...) for each stock
    → ✅ propagate() 内部有完整的 _log_state + store_decision
    → 但仅保存了每支个股的报告和决策，没有保存"这些 report 属于哪次板块扫描"

  Phase 4 (Python 直接 LLM):
    comparison_report → 生成横向对比
    → ❌ 没有保存

  CLI 层:
    → ❌ 只显示到终端，没有 save_report_to_disk 等价逻辑
    → ❌ --output 只写了简单的拼接，不像单股的 reports/ 目录结构
```

### 1.3 差距矩阵

| 能力 | 单股 `propagate()` | 板块 `sector_scan()` |
|------|:--:|:--:|
| 中间报告 JSON 存档 | ✅ `_log_state()` | ❌ |
| 最终决策持久化 | ✅ 写 `trading_memory.md` | ❌ (仅 Phase 3 子调用有) |
| 延迟收益复盘 | ✅ `_resolve_pending_entries` | ❌ |
| 历史教训注入 | ✅ `get_past_context` | ❌ |
| 完整 Markdown 报告导出 | ✅ `save_report_to_disk()` | ❌ |
| CLI `--output` | ✅ 目录树结构 | ⚠️ 简单拼接 |

---

## 2. 设计目标

新增三层持久化：

| 层级 | 目标 | 对标单股 |
|------|------|---------|
| **L1: 报告存档** | `sector_scan()` 调用结束时，保存 Phase 1-4 全部中间产物到磁盘 | `_log_state() + save_report_to_disk()` |
| **L2: 决策记忆** | 记录本次板块扫描的结论（板块配置建议 + 个股排名），供未来复盘 | `store_decision()` |
| **L3: 延迟复盘** | 下一次扫描同一板块时，回测上次的板块级推荐，LLM 反思对错 | `_resolve_pending_entries()` + `get_past_context()` |

---

## 3. L1：报告存档

### 3.1 存储路径设计

```
results_dir/
  {sector_board}/                          ← 新建：板块维度目录
    SectorScan_logs/                       ← 对标单股的 TradingAgentsStrategy_logs/
      scan_state_{date}.json              ← 完整 state dump
    reports/
      {date}/
        1_sector_overview.md              ← Phase 1 报告
        2_screening.md                    ← Phase 2 报告
        per_stock/
          {ticker1}_analysis.md           ← Phase 3 逐股报告
          {ticker2}_analysis.md
        comparison.md                     ← Phase 4 对比报告
        complete_report.md                ← 整合版

对比单股路径:
results_dir/{ticker}/TradingAgentsStrategy_logs/full_states_log_{date}.json
results_dir/{ticker}/{date}/reports/market.md, fundamentals.md, ..., complete_report.md
```

### 3.2 实现方式

在 `sector_scan()` 末尾增加 `_log_sector_state()` 方法：

```python
def _log_sector_state(self, board_name: str, trade_date: str,
                       result: dict) -> None:
    """保存板块扫描的完整 state 到 JSON 文件。

    对标单股的 _log_state() — 但保存的是 SectorScanState 的全部字段。
    """
    safe_name = safe_ticker_component(board_name)
    directory = Path(self.config["results_dir"]) / safe_name / "SectorScan_logs"
    directory.mkdir(parents=True, exist_ok=True)

    log_path = directory / f"scan_state_{trade_date}.json"
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(self._make_sector_state_serializable(result), f, indent=4,
                  ensure_ascii=False)
```

CLI 层增加 `save_sector_report_to_disk()` 函数（对标单股的 `save_report_to_disk()`），在 `--output` 或默认路径下写出完整的 Markdown 目录树。

### 3.3 独立于 `--output` 的自动保存

单股的 `_log_state()` 是**无条件自动执行**的（不需要用户传 `--output`）。板块扫描也应该如此——每次运行自动存档，`--output` 只是额外指定一个用户友好的导出路径。

```python
# sector_scan() 方法末尾新增
self._log_sector_state(board_name, trade_date, result)
```

---

## 4. L2：板块决策记忆

### 4.1 板块需要记录什么？

单股决策记录的是：

```
[{date} | {ticker} | {rating} | pending]
DECISION:
<完整的 PortfolioManager 决策文本>
```

板块决策需要记录的是**更高一层的板块视角**：

```
[{date} | sector:{board_name} | {allocation} | pending]
BOARD_SCAN:
  Region: CN
  Classification: industry
  板块展望: <sector_overview 摘要>
  选股结果:
    1. {ticker1} ({name}) — {rating1}
    2. {ticker2} ({name}) — {rating2}
    3. {ticker3} ({name}) — {rating3}
  板块配置建议: <comparison_report 的 sector_allocation 字段>
```

### 4.2 存储方案选择

| 方案 | 优点 | 缺点 |
|------|------|------|
| **A: 扩展 TradingMemoryLog** | 复用现有 parser / rotation / 原子写入 | tag 格式需要兼容新字段 |
| **B: 新建 SectorMemoryLog** | 独立 schema，不影响现有逻辑 | 重复代码 (parser / rotation) |

**推荐方案 A** — 共用同一个 `trading_memory.md` 文件，用 tag 区分类型：

```
现有格式:
[2026-06-29 | 002371.SZ | Buy | pending]

新增板块格式:
[2026-06-29 | sector:半导体 | Overweight | pending]  ← ticker 字段改为 "sector:{name}"
```

这样做的好处：
- `load_entries()` 不需要改动
- `get_pending_entries()` 仍然可以找出所有 pending（包括板块的）
- `get_past_context()` 可以用 `ticker.startswith("sector:")` 过滤板块记录
- 同一个文件、同一套 rotation 规则

### 4.3 实现方式

在 `sector_scan()` 末尾，调用新的 `store_sector_decision()`：

```python
# trading_graph.py: sector_scan() 末尾
self.memory_log.store_sector_decision(
    board_name=board_name,
    trade_date=trade_date,
    allocation=comparison_report 中提取的配置建议,
    shortlist=shortlist,
    shortlist_names=shortlist_names,
    per_stock_ratings=[s["rating"] for s in per_stock],
    sector_overview=result["sector_overview_report"][:800],
)
```

`TradingMemoryLog.store_sector_decision()`:

```python
def store_sector_decision(
    self,
    board_name: str,
    trade_date: str,
    allocation: str,
    shortlist: list[str],
    shortlist_names: list[str],
    per_stock_ratings: list[str],
    sector_overview: str,
) -> None:
    """记录一次板块扫描的结论（Phase A 写入）。"""
    if not self._log_path:
        return

    # 组装板块扫描 card
    stock_lines = []
    for i, (tkr, name) in enumerate(zip(shortlist, shortlist_names)):
        r = per_stock_ratings[i] if i < len(per_stock_ratings) else "n/a"
        stock_lines.append(f"  {i+1}. {tkr} ({name}) — {r}")

    entry_id = f"sector:{board_name}"

    # 防止重复（同一板块同一天不记录两次）
    if self._log_path.exists():
        raw = self._log_path.read_text(encoding="utf-8")
        if f"[{trade_date} | {entry_id} |" in raw and "| pending]" in raw:
            return

    tag = f"[{trade_date} | {entry_id} | {allocation} | pending]"
    body = (
        f"BOARD_SCAN:\n"
        f"  Board: {board_name}\n"
        f"  Allocation: {allocation}\n"
        f"  Overview: {sector_overview[:300]}\n"
        f"  Shortlist:\n"
        + "\n".join(stock_lines)
    )
    entry = f"{tag}\n\nDECISION:\n{body}{self._SEPARATOR}"
    with open(self._log_path, "a", encoding="utf-8") as f:
        f.write(entry)
```

---

## 5. L3：延迟复盘

### 5.1 板块复盘的衡量标准

个股复盘衡量的是：**推荐的 Buy/Sell 方向对了没？超额收益多少？**

```
raw_return  = (持有期后股价 - 决策时股价) / 决策时股价
alpha_return = raw_return - benchmark_return
```

板块复盘需要衡量的东西不同——板块扫描不推荐单支股票，而是推荐 **"超配/标配/低配"整个板块 + 一个排序**。所以复盘应该是：

| 复盘维度 | 测量方式 | 数据源 |
|---------|---------|--------|
| **板块方向是否准确** | 板块指数 (如 BK0740 半导体) 在持有期间的涨跌幅 vs 大盘基准 | akshare 板块指数 |
| **个股排序是否靠谱** | 排名 #1 的股票 是否确实跑赢了 #2、#3 | yfinance 个股价格 |
| **配置建议是否合理** | 如果是 Overweight，板块是否确实跑赢大盘 | 板块指数 vs 基准指数 |

### 5.2 复盘触发时机

与单股一样：**下次扫描同一板块时**，先检查 trading_memory.md 中是否有该板块的 pending entries：

```python
# 在 sector_scan() Phase 1 之前插入
def _resolve_sector_pending(self, board_name: str) -> str | None:
    """复盘上次该板块的扫描结论，返回反思文本供 Agent 注入。"""
    pending = [
        e for e in self.memory_log.get_pending_entries()
        if e["ticker"].startswith("sector:") and e["ticker"] == f"sector:{board_name}"
    ]
    if not pending:
        return None   # 首次扫描此板块，无历史

    reflections = []
    for entry in pending:
        # 1. 从 entry["decision"] 中解析出上次的 shortlist
        # 2. yfinance 拉取各推荐股在持有期的实际收益
        # 3. akshare 拉取板块指数收益
        # 4. LLM 反思：大方向对了吗？选股靠谱吗？
        reflection = self._reflect_on_sector_decision(entry)
        reflections.append(reflection)

    # 批量更新 memory log
    self.memory_log.batch_update_sector_outcomes(reflections)
    return self._format_sector_reflections(reflections)
```

### 5.3 板块反思 LLM prompt

```python
def _reflect_on_sector_decision(self, entry: dict) -> dict:
    """对一次板块扫描结论做复盘反思。"""
    # 解析上次的决策
    board_name = entry["ticker"].replace("sector:", "")
    trade_date = entry["date"]
    decision_text = entry["decision"]

    # 从 decision_text 解析出 shortlist（结构化存储在 DECISION block 中）
    shortlist = _parse_shortlist_from_decision(decision_text)
    # ["002371.SZ", "688012.SS", "688008.SS"]

    # 对每支股拉实际收益（复用 _fetch_returns）
    stock_outcomes = []
    for ticker in shortlist:
        raw, alpha, days = self._fetch_returns(
            ticker, trade_date, benchmark=self._resolve_benchmark(ticker)
        )
        stock_outcomes.append({"ticker": ticker, "raw": raw, "alpha": alpha})

    # 板块指数收益（akshare）
    board_return = self._fetch_board_return(board_name, trade_date)

    # LLM 反思
    prompt = (
        "You are a sector strategist reviewing your past board-level "
        "recommendation now that outcomes are known.\n\n"
        f"Sector: {board_name}\n"
        f"Decision date: {trade_date}\n"
        f"Sector index return: {board_return:+.1%}\n\n"
        f"Recommended stocks and their returns:\n"
    )
    for s in stock_outcomes:
        prompt += f"  {s['ticker']}: raw={s['raw']:+.1%}, alpha={s['alpha']:+.1%}\n"

    prompt += (
        "\nWrite 3-5 sentences of plain prose:\n"
        "1. Was the sector allocation direction correct?\n"
        "2. Did the ranked picks beat the sector average?\n"
        "3. One concrete lesson for the next sector scan.\n"
    )
    reflection = self.quick_thinking_llm.invoke(prompt).content

    return {
        "trade_date": trade_date,
        "ticker": f"sector:{board_name}",
        "board_return": board_return,
        "stock_outcomes": stock_outcomes,
        "reflection": reflection,
    }
```

### 5.4 板块指数收益获取

新增 `_fetch_board_return()` 方法：

```python
def _fetch_board_return(self, board_name: str, trade_date: str,
                         holding_days: int = 21) -> float | None:
    """获取板块指数在持有期间的收益率。

    CN 区域: 用 akshare stock_board_industry_hist_em 获取 K 线
    US 区域: 用 yfinance Sector.ticker.history 获取指数走势
    """
    if self.config.get("sector_data_vendors", {}).get("CN") == "akshare":
        # akshare 路径
        import akshare as ak
        start = datetime.strptime(trade_date, "%Y-%m-%d")
        end = start + timedelta(days=holding_days + 7)
        df = ak.stock_board_industry_hist_em(
            symbol=board_name,
            start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
            period="日k",
        )
        if df is None or df.empty or len(df) < 2:
            return None
        return float((df["收盘"].iloc[-1] - df["收盘"].iloc[0]) / df["收盘"].iloc[0])
    else:
        # yfinance 路径
        sector = yf.Sector(board_name)
        hist = sector.ticker.history(start=trade_date, end=...)
        ...
```

### 5.5 板块历史上下文注入

与单股 `get_past_context(ticker)` 对标，新增 `get_sector_past_context(board_name)`：

```python
def get_sector_past_context(self, board_name: str, n_entries: int = 3) -> str:
    """返回该板块历史扫描的复盘教训，注入到 Phase 4 Comparison Agent prompt 中。"""
    entries = [e for e in self.memory_log.load_entries()
               if e["ticker"] == f"sector:{board_name}" and not e.get("pending")]

    if not entries:
        return ""

    parts = [f"## 历史板块扫描复盘 ({board_name})"]
    for e in entries[-n_entries:]:
        parts.append(f"[{e['date']}]\n{e.get('reflection', '')}")
    return "\n\n".join(parts)
```

注入到 Phase 4 Comparison Agent 的 prompt 中：

```python
# sector_analyst.py: create_comparison_analyst
past_context = state.get("sector_past_context", "")
if past_context:
    prompt = f"历史复盘教训:\n{past_context}\n\n" + prompt
```

---

## 6. State 扩展

`SectorScanState` 新增字段：

```python
class SectorScanState(MessagesState):
    # ... 现有字段不变 ...

    # ── L2/L3: 持久化 & 复盘 ───────────────────────────
    sector_past_context: Annotated[
        str, "历史板块扫描复盘教训，注入 Phase 4 prompt"
    ]
    # 运行时由 Python 编排层注入（不走 Graph 的 node）
```

---

## 7. 编排层修改

`sector_scan()` 方法改造：

```python
def sector_scan(self, board_name, trade_date, region="CN",
                classification="industry", top_n=5, run_deep=True):
    # ... 现有 Phase 1-2 ...

    # ── Phase 3 (不变) ────────────────────────────────
    # ... 逐股 propagate() ... 

    # ── Phase 3.5: 板块复盘 & 上下文 ──────────────────
    sector_past = self._resolve_sector_pending(board_name)
    # 复盘上次该板块的扫描结果（如果有 pending entries）

    # ── Phase 4: 横向对比 ─────────────────────────────
    if per_stock:
        comp_agent = create_comparison_analyst(self.deep_thinking_llm)
        comp_state = {
            "sector_of_interest": board_name,
            "region": region,
            "per_stock_results": per_stock,
            "sector_past_context": sector_past,   # ← 注入历史教训
        }
        comp_result = comp_agent(comp_state)
        comparison_report = comp_result.get("comparison_report", "")

    # ── 持久化 ───────────────────────────────────────
    # L1: 报告存档
    self._log_sector_state(board_name, trade_date, result)

    # L2: 决策记忆（Phase A 写入）
    if per_stock and comparison_report:
        allocation = _extract_allocation(comparison_report)
        self.memory_log.store_sector_decision(
            board_name=board_name,
            trade_date=trade_date,
            allocation=allocation,
            shortlist=shortlist,
            shortlist_names=shortlist_names,
            per_stock_ratings=[s["rating"] for s in per_stock],
            sector_overview=result["sector_overview_report"][:800],
        )

    return result
```

---

## 8. CLI 保存逻辑增强

CLI 现有的 `--output` 路径做一个简单的文本拼接。改为对标单股的 `save_sector_report_to_disk()` ——写出目录树结构：

```python
def save_sector_report_to_disk(result, board_name, trade_date, save_path):
    """Save sector scan report with subdirectory structure."""
    save_path.mkdir(parents=True, exist_ok=True)

    # 1. Sector Overview
    overview_dir = save_path / "1_sector_overview"
    overview_dir.mkdir(exist_ok=True)
    (overview_dir / "overview.md").write_text(
        result["sector_overview_report"], encoding="utf-8"
    )

    # 2. Screening
    screening_dir = save_path / "2_screening"
    screening_dir.mkdir(exist_ok=True)
    (screening_dir / "screening.md").write_text(
        result["screening_report"], encoding="utf-8"
    )

    # 3. Per-stock deep analysis
    if result.get("per_stock_results"):
        per_stock_dir = save_path / "3_per_stock"
        per_stock_dir.mkdir(exist_ok=True)
        for s in result["per_stock_results"]:
            (per_stock_dir / f"{s['ticker']}_{s.get('name','')}.md").write_text(
                s.get("thesis", ""), encoding="utf-8"
            )

    # 4. Comparison
    if result.get("comparison_report"):
        comparison_dir = save_path / "4_comparison"
        comparison_dir.mkdir(exist_ok=True)
        (comparison_dir / "comparison.md").write_text(
            result["comparison_report"], encoding="utf-8"
        )

    # 5. Complete report
    sections = [...]
    (save_path / "complete_report.md").write_text(
        "\n\n".join(sections), encoding="utf-8"
    )
```

---

## 9. 文件变更清单

### 新增文件

无。

### 修改文件

| 文件 | 变更 | 说明 |
|------|------|------|
| `tradingagents/agents/utils/memory.py` | +80 行 | 新增 `store_sector_decision()`、`get_sector_past_context()`、相关 parser |
| `tradingagents/graph/trading_graph.py` | +150 行 | 新增 `_log_sector_state()`、`_resolve_sector_pending()`、`_fetch_board_return()`；修改 `sector_scan()` |
| `tradingagents/agents/analysts/sector_analyst.py` | +10 行 | Comparison Agent prompt 增加 past_context 注入 |
| `tradingagents/agents/utils/agent_states.py` | +3 行 | SectorScanState 新增 `sector_past_context` |
| `tradingagents/graph/reflection.py` | +30 行 | 新增 `reflect_on_sector_scan()` 方法 |
| `cli/main.py` | +60 行 | 新增 `save_sector_report_to_disk()`；修改 sector_scan 命令的保存路径 |
| `tradingagents/default_config.py` | +3 行 | 新增 `sector_scan_holding_days` 默认值 |

---

## 10. 实现路径

建议分 **2 步**：

### Step 1：L1 报告存档 + CLI 保存增强（1 天）

```
1. _log_sector_state()       ← JSON 自动存档
2. save_sector_report_to_disk ← Markdown 目录树导出
3. CLI --output 增强
```

**无需改动现有架构**——纯增加存储逻辑。

### Step 2：L2/L3 决策记忆 + 复盘（1-2 天）

```
4. store_sector_decision()    ← 写 trading_memory.md
5. _fetch_board_return()      ← 板块指数收益获取
6. _resolve_sector_pending()   ← 复盘触发 + LLM 反思
7. get_sector_past_context()   ← 复盘教训注入 Phase 4
8. Reflection 扩展
```

**需要改动 trading_graph.py + memory.py + reflection.py**。

---

## 11. 风险

| 风险 | 缓解 |
|------|------|
| `trading_memory.md` 格式变化导致旧 parser 不兼容 | 用 `ticker.startswith("sector:")` 区分，不改变现有 tag 格式；旧 parser 的 `load_entries()` 对 `ticker=null` 直接跳过 |
| 板块指数数据 akshare 不可靠 (WSL 问题) | `_fetch_board_return()` 失败 → 跳过复盘（不阻塞流程），下次扫描再试 |
| 复盘增加 LLM 调用次数 | 只在有 pending entries 时才触发，一般调用 < 5 次 |
| 模块判断方向不精确 | 用板块指数涨跌 vs 基准指数涨跌做量化判断，LLM 只负责"定性反思" |
