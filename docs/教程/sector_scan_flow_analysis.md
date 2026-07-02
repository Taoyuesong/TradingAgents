# 板块扫描全流程分析

> 以 `tradingagents sector-scan "半导体" --deep -n 3` 为例，从终端敲下回车到最终结果输出的完整代码级追踪。

---

## 概览

整个命令执行分为 **5 个阶段**（Phase 0-4），跨越 CLI、LangGraph、Python 编排三层：

```
Phase 0   CLI 参数解析 + 图初始化           cli/main.py, trading_graph.py
Phase 1   板块全景分析 (LangGraph)           sector_graph.py, sector_analyst.py
Phase 2   智能选股 + 结构化提取              sector_graph.py, trading_graph.py
Phase 3   逐股深度分析 (Python 循环)         trading_graph.py, propagate()
Phase 4   横向对比 & 排序 (Python 直接 LLM)  trading_graph.py, sector_analyst.py
```

**总计**：~60 次 LLM 调用（55 次 quick + 5 次 deep），~22 次数据 API 请求，耗时约 5-15 分钟。

---

## Phase 0：CLI 参数解析 & 图初始化

### 0.1 命令入口

**文件**：`cli/main.py:1337` — `sector_scan()` 函数

```python
@app.command()
def sector_scan(
    board: str = typer.Argument(...),      # "半导体"
    region: str = typer.Option("CN"),       # --region CN
    classification: str = typer.Option("industry"),  # --classification industry
    trade_date: str = typer.Option(None),   # --date (默认今天)
    top: int = typer.Option(5),            # --top 3
    deep: bool = typer.Option(False),      # --deep
    output: str = typer.Option(None),      # --output
):
```

**解析结果**：

| 参数 | 值 | 来源 |
|------|-----|------|
| `board` | `"半导体"` | 命令行参数 |
| `region` | `"CN"` | 默认值 |
| `classification` | `"industry"` | 默认值 |
| `trade_date` | `datetime.now()` | 代码第 1374 行 |
| `top_n` | `3` | `--top 3` |
| `run_deep` | `True` | `--deep` |

### 0.2 配置装配

**代码位置**：`cli/main.py:1376-1379`

```python
config = CFG.copy()
config["sector_scan_top_n"] = top    # 3
config["sector_scan_default_region"] = region    # "CN"
config["sector_scan_default_classification"] = classification  # "industry"
```

config 中与本次运行相关的关键配置项：

| 配置键 | 值 | 作用 |
|--------|-----|------|
| `llm_provider` | `"deepseek"` | LLM 供应商 |
| `deep_think_llm` | `"deepseek-v4-pro"` | Phase 3 中 Research Manager / PM 用的模型 |
| `quick_think_llm` | `"deepseek-v4-flash"` | 所有其他 Agent 用的模型 |
| `max_debate_rounds` | `1` | 多空辩论轮次 |
| `max_risk_discuss_rounds` | `1` | 风控辩论轮次 |
| `sector_data_vendors.CN` | `"akshare"` | CN 区域数据源 |
| `sector_data_vendors.US` | `"yfinance"` | US 区域数据源 |
| `data_vendors.sector_data` | `"yfinance"` | 默认 sector vendor（会被 sector_data_vendors 覆盖） |
| `data_vendors.core_stock_apis` | `"yfinance"` | Phase 3 个股 OHLCV 数据源 |
| `data_vendors.fundamental_data` | `"yfinance"` | Phase 3 个股基本面数据源 |
| `benchmark_map[".SS"]` | `"000001.SS"` | 上证综指作为 A 股 benchmark |
| `benchmark_map[".SZ"]` | `"399001.SZ"` | 深证成指作为 A 股 benchmark |

### 0.3 TradingAgentsGraph 初始化

**代码位置**：`cli/main.py:1406-1410`

```python
graph = TradingAgentsGraph(
    selected_analysts=("market", "fundamentals"),  # 只选 2 个 analysts 以省 token
    debug=False,
    config=config,
)
```

`TradingAgentsGraph.__init__`（`trading_graph.py:49-143`）做的事：

```
1. set_config(config)                       # 写入全局配置
2. os.makedirs(缓存目录)                     # 确保目录存在
3. _get_provider_kwargs()                   # temperature、thinking_level 等
4. deep_client = create_llm_client(
       "deepseek", "deepseek-v4-pro")       # → DeepSeekChatOpenAI
5. quick_client = create_llm_client(
       "deepseek", "deepseek-v4-flash")     # → DeepSeekChatOpenAI
6. self.deep_thinking_llm / quick_thinking_llm
7. TradingMemoryLog(config)                 # 记忆日志（== --deep 时会写入）
8. _create_tool_nodes()                     # 创建所有工具的 ToolNode
       ┌──────────────┬──────────────────────────────────┐
       │ market       │ get_stock_data, get_indicators,  │
       │              │ get_verified_market_snapshot     │
       │ fundamentals │ get_fundamentals, get_balance_   │
       │              │ sheet, get_cashflow, get_income_ │
       │              │ statement                        │
       │ sector  ★   │ get_board_components,             │
       │              │ get_board_list,                  │
       │              │ get_board_index_trend,           │
       │              │ get_board_fund_flow              │
       └──────────────┴──────────────────────────────────┘
9. ConditionalLogic(max_debate_rounds=1, max_risk=1)
10. GraphSetup → 主单股分析图 (15 节点，Phase 3 使用)
11. SectorGraphSetup → 板块扫描图 (5 节点，Phase 1-2 使用)
12. self.graph = 主图编译
13. self.sector_graph = 板块图示图编译
```

**两份独立的 LangGraph**：

| 图 | 用途 | 节点数 | 使用阶段 |
|----|------|--------|---------|
| `self.graph` | 单股深度分析 | 15 | Phase 3 |
| `self.sector_graph` | 板块扫描 | 5 | Phase 1-2 |

**注意**：CLI 的 `sector-scan` 固定使用 `("market", "fundamentals")` 两个 analysts。这是因为板块扫描中的个股深度分析（Phase 3）是独立的 `propagate()` 调用，不走主图。如果不想深入分析个股，就不需要任何 analyst — `--no-deep` 模式完全不碰主图。

### 0.4 CLI 进度展示

**代码位置**：`cli/main.py:1412-1422`

```python
with console.status("Scanning 半导体 (A股)...") as status:
    status.update("Phase 1: Fetching board data...")
    result = graph.sector_scan(
        board_name="半导体",
        trade_date="2026-06-29",
        region="CN",
        classification="industry",
        top_n=3,
        run_deep=True,
    )
```

`console.status` 是一个 Rich 旋转动画。因为 `debug=False`，不会实时流式展示内部节点进度 — 用户看到的是一个旋转的 spinner + "Scanning 半导体 (A股)..."。

`result` 返回后，CLI 按顺序渲染：

1. `Rule("Sector Overview Report")` → Markdown 渲染 overview（前 3000 字）
2. `Rule("Screening Results")` → Markdown 渲染 screening（前 2000 字）
3. 短名单表格（`# | Ticker | Name`）
4. 如果 `--deep`：逐股分析 Panel + 横向对比 Report
5. 如果 `--output`：写 Markdown 报告文件

---

## Phase 1：板块全景分析

### 1.1 Graph 启动

**代码位置**：`trading_graph.py:534-543`

```python
init_state = {
    "messages": [("human", "半导体")],   # LangGraph 初始消息
    "sector_of_interest": "半导体",
    "region": "CN",
    "classification": "industry",
    "trade_date": "2026-06-29",
    "per_stock_results": [],           # Phase 3 才填充
}
scan_result = self.sector_graph.invoke(init_state)
```

### 1.2 LangGraph 节点流转

**Graph**：`sector_graph.py` — 5 个节点，6 条边

```
START
  │
  ▼
┌──────────────────┐
│ Sector Overview   │  ← 入口节点
│ (create_sector_   │
│  analyst)         │
└──────┬───────────┘
       │ conditional_edge: should_continue_sector()
       │
       ├─ has tool_calls ──→ tools_sector_overview
       │                          │
       │                          └──→ Sector Overview (返回结果)
       │
       └─ no tool_calls ──→ Msg Clear Sector
                                  │
                                  ▼
                            ┌──────────────────┐
                            │ Screening Agent   │
                            │ (create_screening_│
                            │  analyst)         │
                            └──────┬───────────┘
                                   │ conditional_edge: should_continue_screening()
                                   ├─ has tool_calls → tools_sector_screening → Screening Agent
                                   └─ no tool_calls → END
```

**双 ToolNode 设计**：为什么有两个独立的 tool 节点而不是共享一个？

```
❌ 共享节点的问题:
   tools_sector → Sector Overview   (固定的 edge)
   但 Screening Agent 的 tool 返回也会回到 Sector Overview → 死循环

✅ 双节点方案:
   tools_sector_overview → Sector Overview    (SectorOverview 的工具专用)
   tools_sector_screening → Screening Agent   (ScreeningAgent 的工具专用)
```

### 1.3 Sector Overview Agent 内部逻辑

**代码位置**：`sector_analyst.py:24-99`

```
create_sector_analyst(llm=quick_thinking_llm)
  → 返回 sector_analyst_node(state: SectorScanState)

sector_analyst_node 执行流程:
  1. 从 state 中读取:
     - board_name = "半导体"
     - current_date = "2026-06-29"
     - region = "CN"
     - classification = "industry"

  2. 组装工具列表:
     tools = [get_board_components, get_board_list]

  3. 构建 system_message (中文 prompt):
     "你是一位行业研究策略师。你的任务是对'半导体'（行业板块）
      进行一次全面的板块全景分析。"
     "先调用 get_board_components 获取成分股列表和数据，
      如需查看可用的板块全列表可调用 get_board_list。"

  4. ChatPromptTemplate:
     system: "你是一个有帮助的 AI 助手..." + tool_names + system_message
     参数: current_date, board_name, instrument_context (来自 state)

  5. chain = prompt | llm.bind_tools(tools)
     result = chain.invoke(state["messages"])

  6. 如果 result 没有 tool_calls → 工具调用已完成，输出报告
     如果有 tool_calls → 返回 result，等待下一次 invoke (tools 调用后)
```

### 1.4 数据工具调用路线

当 LLM 决定调用 `get_board_components(board_name="半导体", region="CN", classification="industry")`：

```
┌─────────────────────────────────────────────────────────────────┐
│ LangChain ToolNode                                             │
│                                                               │
│ 工具签名:                                                      │
│ get_board_components(                                         │
│   board_name: Annotated[str, "板块名称"]    → "半导体"          │
│   region: Annotated[str, "CN / US"]         → "CN"             │
│   classification: Annotated[str, "分类"]    → "industry"        │
│ )                                                             │
│        │                                                      │
│        ▼                                                      │
│ sector_tools.py:33-40                                         │
│   route_to_vendor(                                            │
│     "get_board_components",                                   │
│     "半导体",                                                   │
│     classification="industry",                                │
│     region="CN",                                              │
│     vendor_override=_vendor("CN")  → "akshare"                │
│   )                                                           │
└─────────────────────────────────────────────────────────────────┘
          │
          ▼
┌─────────────────────────────────────────────────────────────────┐
│ interface.py:route_to_vendor()                                  │
│                                                                │
│ 1. 找到 method "get_board_components" 对应 category "sector_data"│
│ 2. vendor_config = "akshare" (来自 vendor_override)             │
│ 3. vendor_chain = ["akshare"]                                  │
│ 4. impl_func = VENDOR_METHODS["get_board_components"]["akshare"]│
│    = akshare_sector.get_board_components_akshare               │
│ 5. 调用 impl_func("半导体", classification="industry")          │
│    (**kwargs 吸收掉 region，akshare 不需要这个参数)              │
└─────────────────────────────────────────────────────────────────┘
          │
          ▼
┌─────────────────────────────────────────────────────────────────┐
│ akshare_sector.py:153-191                                      │
│                                                                │
│ def get_board_components_akshare(board_name, classification,    │
│                                  **kwargs):                     │
│   ak = _get_ak()  → import akshare                             │
│                                                                │
│   如果 classification == "concept":                             │
│     df = ak.stock_board_concept_cons_em(symbol="半导体")         │
│   否则:                                                         │
│     df = ak.stock_board_industry_cons_em(symbol="半导体")        │
│                                                                │
│   返回 _format_board_components(df, "半导体")                    │
│     → 格式化 178 行成分股数据为文本报告                           │
│       "# Board Constituents: 半导体"                            │
│       "# 178 stocks"                                          │
│       "序号 代码 名称 最新价 涨跌幅 市盈率-动态 市净率..."         │
│       "  1 688689 银河微电 55.88 +19.99% 98.81 5.79"           │
│       "  2 688432 有研硅 36.50 +18.12% 227.37 10.27"           │
│       "  ..."                                                 │
└─────────────────────────────────────────────────────────────────┘
          │
          ▼
┌─────────────────────────────────────────────────────────────────┐
│ HTTP 层面：                                                      │
│                                                                │
│ akshare → HTTPS GET push2.eastmoney.com                        │
│   /api/qt/clist/get?pn=1&pz=200&...&fs=m:90+t:2+f:!50          │
│   &fields=f2,f3,f4,f5,f6,f12,f14,f15,f16,f17,...               │
│                                                                │
│ 东方财富返回 JSON:                                               │
│ {                                                              │
│   "rc": 0,                                                     │
│   "data": {                                                    │
│     "total": 178,                                              │
│     "diff": [                                                  │
│       {"f12": "688689", "f14": "银河微电", "f2": 55.88, ...},   │
│       ...                                                      │
│     ]                                                          │
│   }                                                            │
│ }                                                              │
│                                                                │
│ akshare 自动将 JSON 转为 pandas DataFrame                       │
│ → 文本格式化后返回给 Agent                                       │
└─────────────────────────────────────────────────────────────────┘
```

### 1.5 Tool-Calling 循环

Sector Overview Agent 的典型消息流：

```
轮次 1:
  用户消息:  "半导体"  (来自 init_state)
  Agent 输出: AIMessage(
    content="我需要获取半导体板块的成分股数据...",
    tool_calls=[{
      name: "get_board_components",
      args: {board_name: "半导体", region: "CN", classification: "industry"}
    }]
  )
  → conditional_logic.should_continue_sector() 读到 tool_calls
  → 路由到 "tools_sector_overview"

工具调用:
  ToolNode 并行执行所有 tool_calls
  → ToolMessage(name="get_board_components", content="178 stocks...")
  → tools_sector_overview → Sector Overview (edge 自动返回)

轮次 2:
  Agent 收到工具返回数据
  Agent 输出: AIMessage(
    content="# 📊 半导体行业板块全景分析报告\n\n## 一、板块概况\n..."
  )
  → content 中没有 tool_calls
  → conditional_logic.should_continue_sector() 返回 "Msg Clear Sector"
  → 路由到 "Msg Clear Sector" 节点

Msg Clear Sector (create_msg_delete):
  1. 清除所有 messages (RemoveMessage)
  2. 插入 placeholder: "Proceed with your analysis... Analyse the sector: '半导体'."
  → 路由到 "Screening Agent"
```

### 1.6 Phase 1 输出

state 中写入：

```
sector_overview_report = "# 📊 半导体行业板块全景分析报告\n... (4,990 字)"
```

**LLM 调用次数**：1-3 次（取决于工具调用轮数）

---

## Phase 2：智能选股 + 结构化提取

### 2.1 Screening Agent

**代码位置**：`sector_analyst.py:103-164`

与 Sector Overview Agent 结构完全相同，区别是：

1. **工具列表**：只有 `[get_board_components]`（不需要 get_board_list）
2. **System Prompt**：聚焦在筛选决策

```
"你是一位量化选股专家。基于对'半导体'的板块全景分析，
  请从成分股中筛选出 3-5 支最值得深入分析的股票。
  筛选维度（按重要性排序）：
  1. 基本面质量：ROE 水平、营收/利润增长趋势、行业地位
  2. 估值合理性：PE/PB 是否低于或合理于板块均值
  3. 动量与资金：近期涨跌幅趋势、成交量配合
  4. 催化剂：产品周期、政策利好、行业事件

  必须使用 get_board_components 工具获取最新的成分股数据，
  从中选取真实存在的股票代码。每支附 2-3 句筛选理由。

  板块概览摘要（参考）：
  <Phase 1 的 overview 前 800 字>"
```

LLM 读取 overview + 成分股数据 → 输出筛选报告。

### 2.2 结构化短名单提取 (Phase 2b)

**问题**：Screening Agent 的输出是**自由文本 Markdown**，没有结构化的 ticker 列表。Phase 3 需要精确的股票代码列表。

**解决方案**：`_extract_shortlist()` 方法

**代码位置**：`trading_graph.py:443-499`

```
流程:
  1. 构建 prompt:
     "You just wrote this screening report for the '半导体' sector.
      === SCREENING REPORT ===
      <完整的 screening_report>
      === END ===
      Extract: shortlisted tickers (with exchange suffix), company names,
      screening rationale, and sector outlook."

  2. bind_structured(quick_thinking_llm, ScreeningResult, "Screening Agent")
     → llm.with_structured_output(ScreeningResult)
       其中 ScreeningResult 是 Pydantic schema:
         shortlist: list[str]       # ['002371.SZ', '688012.SS', ...]
         shortlist_names: list[str]  # ['北方华创', '中微公司', ...]
         screening_rationale: str   # 每支 2-3 句理由

  3. structured_llm.invoke(prompt)
     → 返回 ScreeningResult 实例
     → 提取 result.shortlist, result.shortlist_names, result.screening_rationale

  4. 如果 structured output 失败 → 回退到 free-text + 返回空列表
```

### 2.3 Phase 2 输出

```
scan_result = {
    sector_overview_report: "<4,990 字>",
    screening_report: "<筛选理由文本>",
    shortlist: ["002371.SZ", "688012.SS", "688008.SS", "002409.SZ", "603986.SS"],
    shortlist_names: ["北方华创", "中微公司", "澜起科技", "雅克科技", "兆易创新"],
}
```

如果 `--no-deep`，这里直接 return 给 CLI 做渲染 → 结束。

---

## Phase 3：逐股深度分析

### 3.1 编排逻辑

**代码位置**：`trading_graph.py:559-599`

```python
shortlist = scan_result["shortlist"][:top_n]  # 只取前 3 支

for i, ticker in enumerate(shortlist):
    # 1. 代码转换
    if region == "CN" and "." not in ticker:
        ticker = cn_code_to_yahoo(ticker)
        # "002371" → "002371.SZ"
        # "688012" → "688012.SS"

    name = shortlist_names[i]

    # 2. 调用现有完整多智能体流水线
    final_state, decision = self.propagate(ticker, trade_date)

    # 3. 收集结果
    per_stock.append({
        "ticker": ticker,   # "002371.SZ"
        "name": name,        # "北方华创"
        "rating": "Buy",     # parse_rating 提取
        "thesis": "<500-1500 字投资分析>",
    })
```

**为什么 Phase 3 用 Python 循环而不是 LangGraph？**

| LangGraph subgraph | Python 循环 |
|-------------------|-------------|
| state 共享 → messages 污染 | 每次 propagate() 独立 state |
| checkpointer 冲突 | 各自独立的 checkpointer |
| subgraph 无法被 LangGraph 嵌套 | 简单、可控 |
| 并行化复杂 | ThreadPoolExecutor 直接可用 |

### 3.2 cn_code_to_yahoo

**代码位置**：`symbol_utils.py:140-161`

```
akshare 返回的代码格式: "002371", "688012", ...
yfinance 需要的格式:    "002371.SZ", "688012.SS"

映射规则:
  ┌──────────────────┬────────────┐
  │ 代码前缀           │ → 后缀     │
  ├──────────────────┼────────────┤
  │ 60xxxx, 605xxx,  │ .SS (上海) │
  │ 603xxx, 688xxx   │            │
  ├──────────────────┼────────────┤
  │ 00xxxx, 002xxx,  │ .SZ (深圳) │
  │ 003xxx, 30xxxx   │            │
  └──────────────────┴────────────┘
```

### 3.3 propagate() — 现有单股多智能体流水线

**代码位置**：`trading_graph.py:321-441`

对每一支候选股，完整跑一次这个 15 节点图。以 `002371.SZ`（北方华创）为例：

```
propagate("002371.SZ", "2026-06-29")

┌──────────────────────────────────────────────────────────────────────┐
│ Step 1: _resolve_pending_entries()                                  │
│   → 检查 memory log 中有没有上次运行遗留的待回测决策                  │
│   → 如果有，拉取实际价格计算 raw_return / alpha_return               │
│   → LLM 反思（Reflector），记录经验教训                              │
│   → 本次反射结果作为 "past_context" 注入后续 Agent prompt             │
└──────────────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────────────┐
│ Step 2: resolve_instrument_context("002371.SZ", "stock")             │
│   → yfinance 查询:                                                   │
│     yf.Ticker("002371.SZ").info                                     │
│     → company_name: "NAURA Technology Group Co., Ltd."              │
│     → sector: "Technology"                                          │
│     → industry: "Semiconductor Equipment & Materials"               │
│     → marketCap: ...                                                │
│     → country: "China"                                              │
│     → exchange: "SHZ"                                              │
│   → build_instrument_context("002371.SZ", "stock", identity)         │
│     → "The instrument to analyze is `002371.SZ`. Resolved identity:  │
│        Company: NAURA Technology Group Co., Ltd.;                    │
│        Business classification: Technology / Semiconductor Equipment│
│        & Materials; Exchange: SHZ. Do not substitute..."             │
│   → 注入所有 Agent prompt 开头，防止 LLM 幻觉                        │
└──────────────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────────────┐
│ Step 3: 主 Graph (15 节点) 执行                                       │
│                                                                      │
│   ┌─────────────┐    ┌────────────────┐                              │
│   │ Market       │    │ Fundamentals   │  ← 因为我们 CLI 只选了        │
│   │ Analyst      │    │ Analyst        │    ("market", "fundamentals") │
│   │ (技术面)      │    │ (基本面)        │                              │
│   └──────┬───────┘    └───────┬────────┘                              │
│          └──────────┬─────────┘                                       │
│                     ▼                                                │
│          ╔═══════════════════╗                                       │
│          ║ Bull Researcher   ║ 🐂                                    │
│          ║   ↕ 辩论 (×2)     ║                                      │
│          ║ Bear Researcher   ║ 🐻                                    │
│          ╚═══════╤═══════════╝                                       │
│                  ▼                                                   │
│          Research Manager ⚖️                                         │
│          → 结构化输出 ResearchPlan                                    │
│            {                                                         │
│              recommendation: Buy,                                    │
│              rationale: "...",                                       │
│              strategic_actions: "建议在 800-820 元区间建仓..."         │
│            }                                                         │
│                  ▼                                                   │
│          Trader                                                      │
│          → 结构化输出 TraderProposal                                  │
│            {                                                         │
│              action: Buy,                                            │
│              entry_price: 815.0,                                     │
│              stop_loss: 720.0,                                       │
│              position_sizing: "5% of portfolio"                      │
│            }                                                         │
│                  ▼                                                   │
│          ╔══════════════════════════════╗                            │
│          ║ Aggressive / Neutral /        ║                           │
│          ║ Conservative (三方辩论 ×3)     ║                           │
│          ╚══════════════╤═══════════════╝                            │
│                         ▼                                            │
│          Portfolio Manager                                           │
│          (deep_thinking_llm)                                          │
│          → 结构化输出 PortfolioDecision                               │
│            {                                                         │
│              rating: Buy,                                            │
│              executive_summary: "在 800-830 区间首批建仓...",        │
│              investment_thesis: "设备国产替代确定性高，大基金三期...",│
│              price_target: 1050.0,                                    │
│              time_horizon: "6-12 months"                             │
│            }                                                         │
└──────────────────────────────────────────────────────────────────────┘

Step 4: memory_log.store_decision() — 记录本次决策 (Phase A 日志)
Step 5: _log_state() — 存 JSON 到磁盘
Step 6: process_signal() → 用 parse_rating 提取 "Buy"/"Sell" 等
```

**每支股票 LLM 调用细节**：

| Agent | LLM | 结构化输出 | 调用次数 |
|-------|-----|-----------|---------|
| Market Analyst | quick | 否（自由文本） | 2-3 |
| Fundamentals Analyst | quick | 否（自由文本） | 2-3 |
| Bull Researcher | quick | 否（辩论文本） | 1-2 |
| Bear Researcher | quick | 否（辩论文本） | 1-2 |
| Research Manager | deep | ResearchPlan | 1 |
| Trader | quick | TraderProposal | 1 |
| Aggressive Analyst | quick | 否（辩论文本） | 1-2 |
| Neutral Analyst | quick | 否（辩论文本） | 1-2 |
| Conservative Analyst | quick | 否（辩论文本） | 1-2 |
| Portfolio Manager | deep | PortfolioDecision | 1 |
| **小计 (per stock)** | | | **~18** |

### 3.4 DeepSeek 特殊处理

**代码位置**：`openai_client.py:70-111`, `capabilities.py:54-61`

```
DeepSeek V4 结构化输出的限制:
  - supports_tool_choice = False:
    不能发 tool_choice 参数，只能发 tools=[{schema}] 而不指定工具选择

  - preferred_structured_method = "function_calling":
    用 function_calling 模式做结构化输出

  - requires_reasoning_content_roundtrip = True:
    DeepSeek 思考模型返回的 reasoning_content 必须在下一轮对话中回传，
    否则 API 返回 HTTP 400

当 structured_llm.invoke() 返回 None 时:
  invoke_structured_or_freetext() 自动 fallback 到 free-text LLM 调用
  → 功能不会阻塞，只是输出格式不那么结构化
```

### 3.5 Propagate 的数据工具

每个 Agent 绑定的工具及其数据流：

```
Market Analyst:
  get_stock_data("002371.SZ", start, end)
    → interface.py → yfinance
    → yf.Ticker("002371.SZ").history(start, end)
    → CSV 格式 OHLCV 数据
    → Agent 分析趋势、支撑阻力

  get_indicators("002371.SZ", "rsi", "2026-06-29", 30)
    → interface.py → yfinance → stockstats
    → 30 天 RSI 序列
    → Agent 判断超买/超卖

  get_verified_market_snapshot("002371.SZ", "2026-06-29")
    → 当日真实 OHLCV 锚定，防止 Agent 从图表推断错误价格

Fundamentals Analyst:
  get_fundamentals("002371.SZ", "2026-06-29")
    → yf.Ticker("002371.SZ").info
    → Name, Sector, Industry, Market Cap, PE, EPS, ROE, Revenue...
    → Agent 分析公司质量

  get_balance_sheet / get_cashflow / get_income_statement
    → yf.Ticker("002371.SZ").quarterly_balance_sheet 等
    → 财务报表数据
    → Agent 分析财务健康度
```

### 3.6 Phase 3 输出

```
per_stock = [
    {
        ticker: "002371.SZ",
        name: "北方华创",
        rating: "Buy",
        thesis: "**Rating**: Buy\n\n**Executive Summary**: 在 800-830 区间首批建仓...",
    },
    {
        ticker: "688012.SS",
        name: "中微公司",
        rating: "Buy",
        thesis: "...",
    },
    {
        ticker: "688008.SS",
        name: "澜起科技",
        rating: "Hold",
        thesis: "...",
    },
]
```

---

## Phase 4：横向对比 & 排序

### 4.1 Comparison Agent

**代码位置**：`trading_graph.py:601-612`

```python
comp_agent = create_comparison_analyst(self.deep_thinking_llm)
comp_state = {
    "sector_of_interest": "半导体",
    "region": "CN",
    "per_stock_results": per_stock,  # 3 支股票的结果
}
comp_result = comp_agent(comp_state)
```

**注意**：Phase 4 **不走 LangGraph**——直接创建一个 Agent 函数，传入 state dict，拿到返回值。因为 Comparison Agent 不需要工具调用，只需一次 LLM 综合判断。

### 4.2 Comparison Agent 内部逻辑

**代码位置**：`sector_analyst.py:174-218`

```python
def create_comparison_analyst(llm):
    def comparison_analyst_node(state):
        per_stock = state["per_stock_results"]  # 3 支股票的分析结果

        # 为每支股票构建摘要
        for s in per_stock:
            stock_summaries.append(
                f"### {ticker} ({name})\n"
                f"**评级**: {rating}\n"
                f"**分析摘要**: {thesis[:400]}\n"
            )

        # 单次 LLM 调用
        prompt = (
            "你是组合策略师。以下是同一板块'半导体'内多支股票的"
            "深度分析结果，请进行横向对比。\n"
            + "\n".join(stock_summaries)
            + "\n任务:\n"
            " 1. 生成 Markdown 横向对比表\n"
            " 2. 按推荐优先级排序，说明 #1 为什么胜过 #2\n"
            " 3. 给出板块配置建议\n"
        )
        result = llm.invoke(prompt)
        return {"comparison_report": result.content}
```

### 4.3 Phase 4 输出

```
comparison_report = "## 半导体板块 — 横向对比\n"
                    "| 维度 | 北方华创 | 中微公司 | 澜起科技 |\n"
                    "|------|---------|---------|---------|\n"
                    "| **评级** | Buy | Buy | Hold |\n"
                    "| **估值** | PE 91, 设备龙头合理 | PE 111, 高速成长溢价 | PE 101, 芯片设计合理 |\n"
                    "| **成长性** | 平台型布局, 国产替代确定性最强 | 刻蚀技术突破, 订单增速 40%+ | DDR5 渗透+AI HBM |\n"
                    "...\n"
                    "#1 北方华创 > #2 中微公司:\n"
                    "  ...\n"
                    "板块配置建议: 超配半导体设备, 建议板块仓位 15-20%\n"
```

---

## 完整时序图

```
时间 (秒)   事件                                                    LLM调用     数据API
─────────────────────────────────────────────────────────────────────────────────────
 0.0     CLI sector_scan() 启动
 0.1     TradingAgentsGraph.__init__()
           → 创建 2 个 LLM client              (0)
           → 创建 2 个 LangGraph                (0)
           → 创建所有工具                       (0)

 0.5     Phase 1: sector_graph.invoke()
 0.6     ├─ Sector Overview Agent 开始
 1.0     ├─ LLM 决定调用 get_board_components          #1          akshare ×1
 3.0     ├─ 工具返回 178 行成分股
 4.0     ├─ LLM 读数据后决定输出报告 (无更多工具)       #2
 7.0     ├─ sector_overview_report 完成 (4,990字)

 7.0     ├─ Msg Clear Sector
 7.1     ├─ Screening Agent 开始
 7.4     ├─ LLM 决定调用 get_board_components          #3          akshare ×1
 9.0     ├─ LLM 读数据后输出筛选报告                    #4
10.0     ├─ screening_report 完成 (1,500字)

10.0     Phase 2b: _extract_shortlist()
11.0     └─ LLM 提取结构化短名单                       #5

12.0     Phase 3: propagate("002371.SZ")
12.1     ├─ _resolve_pending_entries()                               yfinance ×1
12.5     ├─ resolve_instrument_context()                             yfinance ×1
13.0     ├─ Market Analyst 工具回合                       #6-7       yfinance ×2
16.0     ├─ Fundamentals Analyst 工具回合                #8-9       yfinance ×4
19.0     ├─ Bull/Bear Debate                             #10-11
22.0     ├─ Research Manager (deep)                      #12
25.0     ├─ Trader                                       #13
28.0     ├─ Risk Debate (三方)                           #14-16
31.0     └─ Portfolio Manager (deep)                     #17
32.0     内存日志 + JSON 存档

33.0     Phase 3: propagate("688012.SS")
         ...同上...
53.0     Phase 3: propagate("688008.SS")
         ...同上...
73.0     Phase 4: create_comparison_analyst.invoke()     #55 (deep)

77.0     CLI 渲染结果
         → Rule + Markdown + Table + Panel
80.0     完成

══════════════════════════════════════════════════════════════════════════════
合计:    LLM 调用 ~55 次 (50 quick = deepseek-v4-flash, 5 deep = deepseek-v4-pro)
         数据 API: akshare × 2, yfinance × ~20 (每支股票 ~7 次)
         耗时: ~10 分钟
══════════════════════════════════════════════════════════════════════════════
```

---

## LLM 调用统计表

### 按阶段

| 阶段 | Agent | 模型 | 调用数 | 结构化输出 |
|------|-------|------|--------|-----------|
| Phase 1 | Sector Overview | quick | 2-3 | 否 |
| Phase 2 | Screening Agent | quick | 2-3 | 否 |
| Phase 2b | _extract_shortlist | quick | 1 | ScreeningResult |
| Phase 3 (×3) | Market Analyst | quick | 2-3 × 3 | 否 |
| Phase 3 (×3) | Fundamentals Analyst | quick | 2-3 × 3 | 否 |
| Phase 3 (×3) | Bull/Bear | quick | 2 × 3 | 否 |
| Phase 3 (×3) | Research Manager | **deep** | 1 × 3 | ResearchPlan |
| Phase 3 (×3) | Trader | quick | 1 × 3 | TraderProposal |
| Phase 3 (×3) | Risk Trio | quick | 3 × 3 | 否 |
| Phase 3 (×3) | Portfolio Manager | **deep** | 1 × 3 | PortfolioDecision |
| Phase 4 | Comparison | **deep** | 1 | 否 |
| **合计** | | | **~52-58** | |

### 按模型

| 模型 | 调用数 | 用途 |
|------|--------|------|
| `deepseek-v4-flash` (quick) | ~47-53 | 所有 Analyst、Bull/Bear、Trader、Risk Debate |
| `deepseek-v4-pro` (deep) | 5 | Research Manager × 3, Portfolio Manager × 3, Comparison × 1 |

---

## 数据 API 调用统计表

| 阶段 | API | 来源 | 目标 | 频率 |
|------|-----|------|------|------|
| Phase 1 | akshare `stock_board_industry_cons_em` | 东方财富 | `push2.eastmoney.com` | ×1 |
| Phase 2 | akshare `stock_board_industry_cons_em` | 东方财富 | `push2.eastmoney.com` | ×1 |
| Phase 3 (×3) | yfinance `Ticker.history` | Yahoo | `query1.finance.yahoo.com` | ×1 per stock |
| Phase 3 (×3) | yfinance `Ticker.info` | Yahoo | `query2.finance.yahoo.com` | ×1 per stock |
| Phase 3 (×3) | yfinance 基本面 (4 表) | Yahoo | `query2.finance.yahoo.com` | ×4 per stock |
| Phase 3 (×3) | yfinance 指标 (stockstats) | 本地计算 | N/A | ×1 per stock |
| Phase 3 (×3) | yfinance 回测 (resolve_pending) | Yahoo | `query1...` | ×1 per stock (如有) |
| Phase 3 (×3) | yfinance 身份解析 | Yahoo | `query2...` | ×1 per stock (缓存) |
| **合计** | | | | **akshare × 2, yfinance × ~20** |

---

## 错误处理

### 逐层容错设计

```
Layer 5: CLI
  └─ console.status 捕获顶层异常 → 打印错误 + traceback

Layer 4: sector_scan() (Python 编排)
  └─ per_stock loop 内 try/except
     → propagate() 失败时跳过该 stock，不影响其他
     
Layer 3: propagate() (单股图)
  └─ _resolve_pending_entries 内 try/except
     → 价格不可用 → 跳过该 entry，下次重试
  └─ yfinance API 异常
     → interface.py 的 vendor fallback chain
     → akshare → yfinance (或反向，取决于配置)

Layer 2: LangGraph ToolNode
  └─ _handle_tool_error
     → 工具调用异常 → 不崩溃，返回 ToolMessage(错误信息)
     → Agent 读到错误信息后可以调整策略

Layer 1: structured output
  └─ invoke_structured_or_freetext
     → structured_llm.invoke() 失败
     → 自动 fallback 到 plain_llm.invoke() (free-text)
```

### 常见失败模式

| 失败 | 表现 | 影响 | 恢复 |
|------|------|------|------|
| akshare CDN 拒绝 (WSL) | `ConnectionError: push2.eastmoney.com` | Phase 1 整体失败 | 在 Windows/境内服务器运行 |
| yfinance rate-limit | `VendorRateLimitError` | 某次 API 调用失败 | interface.py 自动换 vendor |
| DeepSeek structured output = None | PM/Research Manager 的 structured result 为空 | 降级为 free-text 输出 | invoke_structured_or_freetext fallback |
| propagate() 中途崩溃 | 某支股票分析失败 | 仅该 stock 结果丢失 | per_stock 循环跳过继续 |
| LLM 返回非标准评论文本 | parse_rating 返回 "Hold" 默认 | 评级不精确 | 不影响流程 |

---

## 关键代码索引

| 文件 | 行号 | 内容 |
|------|------|------|
| `cli/main.py` | 1337-1440 | CLI `sector_scan` 命令 |
| `cli/main.py` | 1406-1410 | TradingAgentsGraph 初始化 |
| `cli/main.py` | 1416-1422 | 调用 `graph.sector_scan()` |
| `trading_graph.py` | 49-143 | `TradingAgentsGraph.__init__` |
| `trading_graph.py` | 138-143 | SectorGraphSetup 初始化 |
| `trading_graph.py` | 161-201 | `_create_tool_nodes()` — sector tool node |
| `trading_graph.py` | 443-499 | `_extract_shortlist()` — Phase 2b |
| `trading_graph.py` | 501-618 | `sector_scan()` — Phase 1-4 编排 |
| `trading_graph.py` | 321-441 | `propagate()` — 单股多智能体流水线 |
| `sector_graph.py` | 24-113 | SectorGraphSetup + 5 节点图 |
| `sector_analyst.py` | 24-99 | Sector Overview Agent |
| `sector_analyst.py` | 103-164 | Screening Agent |
| `sector_analyst.py` | 174-218 | Comparison Agent (Phase 4) |
| `sector_tools.py` | 22-91 | 4 个 `@tool` 包装 |
| `interface.py` | 139-148 | `get_sector_vendor_for_region()` |
| `interface.py` | 153-301 | `route_to_vendor()` 含 vendor_override |
| `akshare_sector.py` | 153-191 | `get_board_components_akshare()` |
| `akshare_sector.py` | 192-215 | `get_board_list_akshare()` |
| `akshare_sector.py` | 220-255 | `get_board_index_trend_akshare()` |
| `akshare_sector.py` | 257-290 | `get_board_fund_flow_akshare()` |
| `yfinance_sector.py` | 102-151 | `get_board_components_yfinance()` |
| `symbol_utils.py` | 140-161 | `cn_code_to_yahoo()` |
| `conditional_logic.py` | 79-90 | `should_continue_sector/screening` |
| `agent_utils.py` | 189-199 | `get_instrument_context_from_state` — 兼容 SectorScanState |
| `agent_utils.py` | 200-222 | `create_msg_delete` — clear node |
| `schemas.py` | 322-428 | `ScreeningResult`, `SectorComparisonReport` 等 |
| `agent_states.py` | 81-112 | `SectorScanState` |
| `default_config.py` | 87-93 | Sector scan 配置项 |
| `capabilities.py` | 54-61 | DeepSeek V4 能力声明 |
| `openai_client.py` | 37-51 | `with_structured_output` — tool_choice 抑制 |
| `openai_client.py` | 70-111 | DeepSeek reasoning_content 往返 |
