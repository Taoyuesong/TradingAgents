# Sector Deep Scan — Technical Plan (v2)

> 板块深度扫描功能：对指定行业板块进行全景分析 + 智能选股 + 候选股深度分析 + 横向对比排序
>
> **v2 更新**：引入 akshare 作为 CN 区域板块数据主源，yfinance 保留用于个股深度分析（Phase 3）

---

## 1. 功能概述

### 1.1 用户视角

```bash
# 东方财富行业板块（A 股，默认）
tradingagents sector-scan --region CN --classification industry "半导体"

# 东方财富概念板块
tradingagents sector-scan --region CN --classification concept "ChatGPT概念"

# 申万行业分类（v2）
tradingagents sector-scan --region CN --classification sw "电子"

# 美股板块（现有 yfinance 路径）
tradingagents sector-scan --region US --classification industry semiconductors

# 深度模式 — 对筛选出的候选股逐个做深度分析
tradingagents sector-scan --region CN "半导体" --top 3 --deep
```

输入一个板块名（如 `"半导体"`、`"新能源汽车"`），输出：

1. **板块全景报告** — 板块涨跌幅、总市值、成分股数量、领涨股、资金流向
2. **智能选股短名单** — 综合筛选出 3~5 支候选
3. **深度个股分析**（可选） — 对每支候选股跑现有 4-Analyst pipeline
4. **横向对比 & 排序推荐** — 多维度对比表格 + 最终推荐排序

### 1.2 与现有功能的关系

```
现有单股分析 (propagate)               新增板块扫描 (sector_scan)
─────────────────────────            ──────────────────────────
输入: AAPL / 601138.SS               输入: "半导体" / "新能源汽车"
处理: 4 分析师 → 多空 → 风控         处理: akshare 板块全景 → 筛选
                                          → [批量 yfinance 单股分析]
                                          → 横向对比排序
输出: Buy/Hold/Sell                  输出: 板块配置建议 + 个股排序 + 理由
```

**板块扫描的 Phase 3 复用现有 `propagate()` pipeline**，Phase 1 & 2 使用 akshare 数据源。

---

## 2. 数据源分工

### 2.1 核心原则：各取所长

```
                    Phase 1-2 (板块全景 + 筛选)       Phase 3 (个股深度分析)
                    ─────────────────────────         ──────────────────────
CN 区域              akshare (东方财富行业板块)          yfinance (现有管线，已验证可用)
US 区域              yfinance Sector/Industry API      yfinance (现有管线)
```

### 2.2 akshare 能提供什么（yfinance CN 做不到的）

| 能力 | akshare API | 说明 |
|------|------------|------|
| 行业板块列表 | `stock_board_industry_name_em()` | 东方财富 ~90 个行业，含中文名、涨跌幅、总市值、领涨股 |
| 行业成分股 | `stock_board_industry_cons_em("半导体")` | 完整成分股列表，含**中文名**、最新价、涨跌幅、市值、PE |
| 概念板块列表 | `stock_board_concept_name_em()` | 东方财富 ~400 个概念板块（如"ChatGPT 概念"、"华为欧拉"） |
| 概念成分股 | `stock_board_concept_cons_em("ChatGPT概念")` | 同上格式 |
| 申万行业分类 | `index_stock_cons()` (v2) | 申万行业指数成分股 |
| 板块指数行情 | `stock_board_industry_hist_em()` | 板块走势 K 线数据 |
| 板块资金流向 | `stock_sector_fund_flow_rank()` | 主力资金净流入/流出 |

### 2.3 yfinance 保留的职责

- Phase 3 个股 OHLCV、财务报表、技术指标、新闻、预测市场 — 全部不动
- US 区域的板块扫描 — 继续用 yfinance Sector/Industry API
- `resolve_instrument_identity` — 解析 A 股 ticker 身份

---

## 3. 架构设计

### 3.1 整体流水线（更新后）

```
用户输入: "半导体" + region=CN + classification=industry
         │
         │  resolve_board_name()      规范化板块名称（模糊匹配 → 精确板块名）
         ▼
   ┌──────────────────────────────────────────────┐
   │  Phase 1: 板块全景分析                        │
   │  ┌─────────────────────────────────────┐      │
   │  │ 数据源: akshare                       │      │
   │  │ - 板块成分股列表 + 中文名 + 实时指标    │      │
   │  │ - 板块指数走势（如需要）               │      │
   │  │ - 资金流向（如需要）                   │      │
   │  └─────────────────────────────────────┘      │
   │  Agent: Sector Overview Agent                 │
   │  输出: 板块市值 / 龙头公司 / 资金面 / 行业趋势  │
   └──────────┬───────────────────────────────────┘
              │
              │  成分股 DataFrame (含 code, name, price, mkt_cap, pe, change_pct)
              ▼
   ┌──────────────────────────────────────────────┐
   │  Phase 2: 智能筛选                            │
   │  ┌─────────────────────────────────────┐      │
   │  │ 数据源: Phase 1 的成分股数据 + 基本面    │      │
   │  │ 策略: LLM 综合判断（估值/动量/基本面/市场地位）│     │
   │  └─────────────────────────────────────┘      │
   │  Agent: Screening Agent                       │
   │  → 输出 3~5 支候选股 (带 ticker code)          │
   └──────────┬───────────────────────────────────┘
              │
              │  shortlist: ["688256.SS", "603986.SS", "688008.SS"]
              ▼
   ┌──────────────────────────────────────────────┐
   │  Phase 3: 深度个股分析                         │
   │  ┌─────────────────────────────────────┐      │
   │  │ 数据源: yfinance (现有 pipeline)      │      │
   │  │ 每支候选股:                            │      │
   │  │   4-Analyst → Bull/Bear → Trader     │      │
   │  │   → Risk Debate → Portfolio Manager  │      │
   │  └─────────────────────────────────────┘      │
   │  复用 propagate()，串行 or 并行               │
   └──────────┬───────────────────────────────────┘
              │
              │  per_stock_results: [{ticker, rating, thesis, ...}]
              ▼
   ┌──────────────────────────────────────────────┐
   │  Phase 4: 横向对比 & 排序                      │
   │  Agent: Comparison Agent                      │
   │  - 多维度对比表格 (估值/成长/动量/风险)          │
   │  - 综合排序: 第一推荐 → 第二推荐 → ...         │
   │  - 板块配置建议                                │
   └──────────┬───────────────────────────────────┘
              │
              ▼
         最终报告 (Markdown)
```

### 3.2 为什么用独立的轻量 Graph

| 考量 | 扩展现有 Graph | 独立 Sector Graph |
|------|---------------|-------------------|
| Graph 复杂度 | 分支爆炸 | 各自简洁 |
| 代码侵入性 | 需改 setup.py、conditional_logic.py | 新文件承载，近零侵入 |
| 复用 propagate() | graph 内部不可嵌套 subgraph | Python 层循环调用，干净 |
| 维护性 | 单 Graph 数十条 conditional_edges | 两个独立模块，职责清晰 |

**结论：独立 Sector Graph + Python 编排 Phase 3。**

---

## 4. 数据层设计

### 4.1 新增数据工具

文件：`tradingagents/agents/utils/sector_tools.py`

核心工具如下（每个工具的底层实现按 region 路由到不同 vendor）：

#### `get_board_components` — 板块成分股（最核心工具）

```python
@tool
def get_board_components(
    board_name: Annotated[str, "板块名称，如 '半导体'、'新能源汽车'"],
    region: Annotated[str, "市场区域: CN / US"] = "CN",
    classification: Annotated[str, "分类体系: industry / concept / sw"] = "industry",
) -> str:
    """获取指定板块的成分股列表，含中文名、最新价、涨跌幅、市值、PE 等指标。
    CN 区域返回东方财富行业/概念板块成分股；
    US 区域返回 yfinance Sector/Industry top companies。
    """
```

CN 区域底层（akshare vendor）：

```python
def get_board_components_akshare(
    board_name: str, classification: str = "industry"
) -> str:
    """调用 akshare 获取东方财富行业板块成分股。"""
    if classification == "concept":
        df = ak.stock_board_concept_cons_em(symbol=board_name)
    else:
        df = ak.stock_board_industry_cons_em(symbol=board_name)

    # akshare 返回的 DataFrame 天然包含：
    #   代码, 名称, 最新价, 涨跌幅, 涨跌额, 成交量, 成交额,
    #   振幅, 最高, 最低, 今开, 昨收, 量比, 换手率,
    #   市盈率-动态, 市净率, 总市值, 流通市值, ...
    if df.empty:
        return f"NO_DATA: 未找到板块 '{board_name}' 的成分股数据"

    return _format_board_components(df, board_name)
```

#### `get_board_list` — 板块目录

```python
@tool
def get_board_list(
    region: Annotated[str, "市场区域: CN / US"] = "CN",
    classification: Annotated[str, "分类体系: industry / concept"] = "industry",
) -> str:
    """获取可用的板块/行业列表。
    CN 区域返回东方财富 ~90 个行业板块或 ~400 个概念板块；
    US 区域返回 yfinance 11 个 GICS 行业板块。
    用于用户输入模糊名称时查找精确板块名。
    """
```

CN 区域底层（akshare vendor）：

```python
def get_board_list_akshare(classification: str = "industry") -> str:
    """返回东方财富行业/概念板块列表。"""
    if classification == "concept":
        df = ak.stock_board_concept_name_em()
    else:
        df = ak.stock_board_industry_name_em()
    # 返回 key 字段: 板块名称, 板块代码, 涨跌幅, 总市值, 领涨股
    return _format_board_list(df, classification)
```

#### `get_board_index_trend` — 板块指数走势（可选 Phase A+）

```python
@tool
def get_board_index_trend(
    board_name: Annotated[str, "板块名称"],
    region: Annotated[str, "市场区域"] = "CN",
    period: Annotated[str, "周期: 5d / 1mo / 3mo / 6mo / 1y"] = "1mo",
) -> str:
    """获取板块指数的历史走势数据。
    用于分析板块整体趋势、支撑位、阻力位。
    """
```

#### `get_board_fund_flow` — 资金流向（可选 Phase A+）

```python
@tool
def get_board_fund_flow(
    region: Annotated[str, "市场区域"] = "CN",
) -> str:
    """获取各板块主力资金净流向排名。
    用于判断资金面热度。
    """
```

### 4.2 供应商路由设计

修改 `tradingagents/dataflows/interface.py`：

```python
# 在 TOOLS_CATEGORIES 中新增
"sector_data": {
    "description": "Sector / industry / concept board data",
    "tools": [
        "get_board_components",
        "get_board_list",
        "get_board_index_trend",
        "get_board_fund_flow",
    ]
}

# 在 VENDOR_METHODS 中注册
"get_board_components": {
    "akshare": get_board_components_akshare,
    "yfinance": get_board_components_yfinance,
},
"get_board_list": {
    "akshare": get_board_list_akshare,
    "yfinance": get_board_list_yfinance,
},
"get_board_index_trend": {
    "akshare": get_board_index_trend_akshare,
},
"get_board_fund_flow": {
    "akshare": get_board_fund_flow_akshare,
},
```

### 4.3 默认配置

修改 `tradingagents/default_config.py`：

```python
# Sector scan configuration
"sector_scan_top_n": 5,
"sector_scan_concurrency": 1,
"sector_scan_default_region": "US",       # "CN" / "US"
"sector_scan_default_classification": "industry",  # "industry" / "concept" / "sw"

# Data vendor: sector data defaults by region
# CN region → akshare (东方财富行业/概念板块)
# US region → yfinance (GICS 行业分类)
"sector_data_vendors": {
    "CN": "akshare",
    "US": "yfinance",
}
```

### 4.4 region 驱动的自动路由

在 `route_to_vendor` 或 tool wrapper 层面，根据 `region` 参数自动选择 vendor：

```python
def _resolve_sector_vendor(region: str) -> str:
    """根据区域自动选择板块数据供应商。"""
    return get_config().get("sector_data_vendors", {}).get(region, "yfinance")

# 工具内部:
def get_board_components(board_name, region="CN", classification="industry"):
    vendor = _resolve_sector_vendor(region)
    return route_to_vendor("get_board_components", board_name, classification,
                           vendor_override=vendor)
```

---

## 5. Agent 设计

### 5.1 Sector Overview Agent（板块全景分析师）

文件：`tradingagents/agents/analysts/sector_analyst.py`

```python
def create_sector_analyst(llm):
    """返回一个 LangGraph node 函数，用于板块全景分析。"""

    def sector_analyst_node(state: SectorScanState):
        tools = [get_board_components, get_board_list, get_board_index_trend]
        # 可选: get_board_fund_flow

        is_cn = state.get("region", "US") == "CN"
        board_type = {
            "industry": "行业板块",
            "concept": "概念板块",
            "sw": "申万行业",
        }.get(state.get("classification", "industry"), "")

        system_message = (
            f"你是一位行业研究策略师。请对 '{state['sector_of_interest']}' 这个"
            f"{board_type}进行全面的全景分析。\n\n"
            "使用工具获取板块数据，然后输出一份综合报告，涵盖：\n"
            "1. 板块概况：成分股数量、总市值、近期涨跌幅、资金流向\n"
            "2. 龙头公司：市值 TOP 10 公司、领涨股、领跌股\n"
            "3. 估值水平：板块平均 PE、PB，与历史区间的比较\n"
            "4. 行业趋势：宏观政策、产业景气度、关键催化剂\n"
            "5. 风险提示：板块面临的主要风险\n\n"
            "报告末尾附一份 Markdown 表格，列出 TOP 10 成分股及关键指标。"
            + get_language_instruction()
        )

        # ... 标准 tool-calling pattern（与现有 Analyst 一致）

    return sector_analyst_node
```

### 5.2 Screening Agent（智能筛选分析师）

```python
def create_screening_analyst(llm):
    """返回一个 node 函数，在板块内筛选最值得关注的股票。"""

    def screening_analyst_node(state: SectorScanState):
        tools = [get_board_components]  # 可能携带额外基本面工具

        system_message = (
            f"你是选股专家。基于板块全景报告和 '{state['sector_of_interest']}' 的"
            f"成分股数据，从中筛选 3-5 支最值得深入分析的股票。\n\n"
            "筛选维度（按重要性排序）：\n"
            "1. 基本面质量：ROE、营收增长、利润率、行业地位\n"
            "2. 估值合理性：PE 相对板块均值是否合理\n"
            "3. 催化剂：近期公告、新产品、政策利好\n"
            "4. 技术面：价格趋势、成交量配合\n\n"
            "要求：必须返回真实存在的股票代码（从成分股数据中选取），"
            "每支附 2-3 句选入理由。"
            + get_language_instruction()
        )

        # ... 标准 pattern

    return screening_analyst_node
```

### 5.3 Comparison & Ranking Agent（横向对比分析师）

```python
def create_comparison_analyst(llm):
    """返回一个 node 函数，对深度分析完成的股票做横向对比。"""

    def comparison_analyst_node(state: SectorScanState):
        # 无 tool — 纯 LLM 综合判断
        per_stock = state.get("per_stock_results", [])
        sector_overview = state.get("sector_overview_report", "")

        prompt = (
            "你是组合策略师。以下是同一板块内多支股票的深度分析结果，请做横向对比：\n\n"
            f"板块背景: {sector_overview[:500]}\n\n"
            "各股分析结果:\n"
        )
        for s in per_stock:
            prompt += f"\n--- {s['ticker']} ({s.get('name', '')}) ---\n"
            prompt += f"评级: {s['rating']}\n"
            prompt += f"投资论点: {s.get('thesis', 'N/A')[:300]}\n"

        prompt += (
            "\n\n任务:\n"
            "1. 生成多维度对比 Markdown 表格 (估值/成长性/动量/风险/机构评级)\n"
            "2. 按推荐优先排序，说明 #1 为什么优于 #2\n"
            "3. 给出板块配置建议 (超配/标配/低配)\n"
            + get_language_instruction()
        )

        # LLM 直接 invoke（无 tool）
        result = llm.invoke(prompt)
        return {"comparison_report": result.content}

    return comparison_analyst_node
```

### 5.4 结构化输出 Schema

扩展 `tradingagents/agents/schemas.py`：

```python
class BoardClassification(str, Enum):
    INDUSTRY = "industry"     # 行业板块
    CONCEPT = "concept"       # 概念板块
    SW = "sw"                 # 申万行业分类


class ScreeningResult(BaseModel):
    """筛选阶段的结构化输出。"""
    board_name: str = Field(description="板块名称")
    board_type: BoardClassification = Field(description="分类体系")
    shortlist: list[str] = Field(
        description="候选股票代码 (3-5 个)，带交易所后缀，如 688256.SS"
    )
    shortlist_names: list[str] = Field(
        description="与 shortlist 一一对应的中文名"
    )
    screening_rationale: str = Field(
        description="每支股票的入选理由，2-3 句"
    )
    sector_outlook: str = Field(
        description="板块近期展望，1 段"
    )


class StockComparisonEntry(BaseModel):
    ticker: str
    name: str
    rating: PortfolioRating
    thesis_summary: str = Field(description="一句话投资论点")


class SectorComparisonReport(BaseModel):
    """横向对比的结构化输出。"""
    ranking: list[StockComparisonEntry] = Field(
        description="按推荐优先排序，最好排第一"
    )
    comparison_table_md: str = Field(
        description="多维度对比 Markdown 表格"
    )
    top_pick_rationale: str = Field(
        description="#1 为什么优于 #2，具体、有证据"
    )
    sector_allocation: str = Field(
        description="板块配置建议：超配/标配/低配 + 仓位建议"
    )
```

---

## 6. State 设计

### 6.1 板块扫描专用 State

扩展 `tradingagents/agents/utils/agent_states.py`：

```python
class SectorScanState(MessagesState):
    """板块扫描 Pipeline 的状态。"""

    # ── 输入 ──
    sector_of_interest: Annotated[str, "板块名称/行业名称"]
    region: Annotated[str, "市场区域: CN / US"]
    classification: Annotated[str, "分类体系: industry / concept / sw"]
    trade_date: Annotated[str, "交易日期 YYYY-MM-DD"]

    # ── Phase 1: 板块全景 ──
    sector_overview_report: Annotated[str, "板块全景分析报告"]
    board_components_raw: Annotated[str, "成分股原始数据（供筛选阶段直接引用）"]

    # ── Phase 2: 筛选 ──
    shortlist: Annotated[list[str], "候选股票代码列表 (3-5)"]
    shortlist_names: Annotated[list[str], "候选股中文名称"]
    screening_report: Annotated[str, "筛选报告"]

    # ── Phase 3: 深度分析 ──
    per_stock_results: Annotated[
        list[dict],
        "每支股票的深度分析结果: {ticker, name, rating, thesis, final_decision}"
    ]

    # ── Phase 4: 横向对比 ──
    comparison_report: Annotated[str, "横向对比与排名报告"]
    final_recommendation: Annotated[str, "最终推荐"]
```

---

## 7. Graph 设计

### 7.1 Sector Graph 节点与边

文件：`tradingagents/graph/sector_graph.py`

```python
class SectorGraphSetup:
    """Builds the sector scanning LangGraph."""

    def __init__(self, quick_thinking_llm, deep_thinking_llm, tool_nodes,
                 conditional_logic):
        ...

    def setup_graph(self):
        workflow = StateGraph(SectorScanState)

        # ── 节点 ──
        workflow.add_node("Sector Overview",
                          create_sector_analyst(self.quick_thinking_llm))
        workflow.add_node("tools_sector", self.tool_nodes["sector"])
        workflow.add_node("Msg Clear Sector", create_msg_delete())
        workflow.add_node("Screening Agent",
                          create_screening_analyst(self.quick_thinking_llm))
        workflow.add_node("Comparison Agent",
                          create_comparison_analyst(self.deep_thinking_llm))

        # ── 边 ──
        workflow.add_edge(START, "Sector Overview")

        # Tool loop: Sector Overview ↔ tools_sector
        workflow.add_conditional_edges(
            "Sector Overview",
            self.conditional_logic.should_continue_sector,
            {"tools_sector": "tools_sector",
             "Msg Clear Sector": "Msg Clear Sector"},
        )
        workflow.add_edge("tools_sector", "Sector Overview")
        workflow.add_edge("Msg Clear Sector", "Screening Agent")
        workflow.add_edge("Screening Agent", "Comparison Agent")
        workflow.add_edge("Comparison Agent", END)

        return workflow
```

**Graph 可视化：**

```
START
  │
  ▼
Sector Overview ◄──── tools_sector
  │ (no tool_calls)         ▲
  ▼                         │ (tool_calls)
Msg Clear Sector ──────────▶│
  │
  ▼
Screening Agent
  │
  ▼
Comparison Agent
  │
  ▼
 END
```

**特点：**
- 4 个节点，非常轻量
- 无多 Agent 辩论 — 板块扫描是信息收集 + 综合判断
- Pattern 与现有一致：Agent ↔ tools 的 tool-calling loop + clear node

### 7.2 Conditional Logic 扩展

在 `tradingagents/graph/conditional_logic.py` 中新增：

```python
def should_continue_sector(self, state: SectorScanState):
    """板块分析是否继续（tool-calling loop）。"""
    messages = state["messages"]
    last_message = messages[-1]
    if last_message.tool_calls:
        return "tools_sector"
    return "Msg Clear Sector"
```

---

## 8. 编排层设计

### 8.1 TradingAgentsGraph 新增 `sector_scan` 方法

文件：`tradingagents/graph/trading_graph.py`

```python
def sector_scan(
    self,
    board_name: str,
    trade_date: str,
    region: str = "CN",
    classification: str = "industry",
    top_n: int = 5,
    run_deep: bool = True,
) -> dict:
    """板块深度扫描。

    Args:
        board_name: 板块名称，如 "半导体"、"新能源汽车"、"ChatGPT 概念"
        trade_date: 交易日期
        region: 市场区域，CN 用 akshare，US 用 yfinance
        classification: 分类体系，CN 支持 industry/concept/sw
        top_n: 深度分析的股票数量
        run_deep: 是否跑 Phase 3-4（False 仅返回板块全景 + 筛选）

    Returns:
        {sector_overview, shortlist, per_stock_results, comparison_report,
         final_recommendation}
    """
    # Phase 1-2: 板块全景 + 筛选 (LangGraph)
    init_state = {
        "messages": [("human", board_name)],
        "sector_of_interest": board_name,
        "region": region,
        "classification": classification,
        "trade_date": str(trade_date),
    }
    scan_result = self.sector_graph.invoke(init_state)

    if not run_deep:
        return scan_result

    # Phase 3: 对候选股逐支做深度分析 (复用现有多智能体 pipeline)
    shortlist = scan_result["shortlist"][:top_n]
    names = scan_result.get("shortlist_names", [])[:top_n]
    per_stock = []
    for i, ticker in enumerate(shortlist):
        final_state, decision = self.propagate(
            ticker, trade_date, asset_type="stock"
        )
        per_stock.append({
            "ticker": ticker,
            "name": names[i] if i < len(names) else "",
            "rating": parse_rating(final_state["final_trade_decision"]),
            "thesis": final_state["final_trade_decision"],
        })

    # Phase 4: 横向对比
    # 把 Phase 3 结果写回 state，再跑 Comparison Agent
    comparison_state = {
        **scan_result,
        "per_stock_results": per_stock,
    }
    comparison = self.deep_thinking_llm.invoke(
        self._build_comparison_prompt(comparison_state)
    )

    return {
        **scan_result,
        "per_stock_results": per_stock,
        "comparison_report": comparison.content,
    }
```

### 8.2 板块名称模糊匹配

CN 区域用户输入的中文板块名可能与 akshare 返回的精确名称不完全一致，需要在 CLI/编排层做一层模糊匹配：

```python
def resolve_board_name(user_input: str, classification: str,
                       region: str) -> str | None:
    """模糊匹配用户输入 → 精确板块名。"""
    if region != "CN":
        return user_input  # US 区域直接透传

    # 拉取板块列表（可缓存）
    if classification == "concept":
        df = ak.stock_board_concept_name_em()
    else:
        df = ak.stock_board_industry_name_em()

    names = df["板块名称"].tolist()

    # 1. 精确匹配
    if user_input in names:
        return user_input

    # 2. 包含匹配（如 "半导体" 包含在 "半导体" 中）
    matches = [n for n in names if user_input in n]
    if len(matches) == 1:
        return matches[0]

    # 3. 多个匹配 → 返回列表让 CLI 提示用户选择
    if len(matches) > 1:
        return matches  # CLI 展示候选列表

    return None  # 无匹配
```

---

## 9. CLI 设计

修改 `cli/main.py`：

```python
@app.command()
def sector_scan(
    board: str = typer.Argument(
        ..., help="板块名称，如 '半导体'、'ChatGPT概念'"
    ),
    region: str = typer.Option(
        "CN", help="市场区域: CN (A股) / US (美股)"
    ),
    classification: str = typer.Option(
        "industry",
        help="分类体系: industry (行业板块) / concept (概念板块) / sw (申万行业)"
    ),
    trade_date: str = typer.Option(
        None, help="交易日期 (YYYY-MM-DD)，默认今天"
    ),
    top: int = typer.Option(
        5, help="深度分析的股票数量"
    ),
    deep: bool = typer.Option(
        False, help="是否跑深度单股分析 (Phase 3-4)"
    ),
    output: str = typer.Option(
        None, help="报告输出路径"
    ),
):
    """板块深度扫描：全景分析 → 智能选股 → [深度分析] → 横向对比。"""
    ...
```

### CLI 交互流程

```
1. 用户输入 tradingagents sector-scan "半导体" --region CN
        │
2. 模糊匹配 resolve_board_name("半导体") → "半导体" (精确命中)
        │       如果有歧义（如输入 "汽车"），列出 ["汽车整车", "汽车零部件",
        │       "新能源汽车", ...] 让用户选择
        │
3. 调用 ta.sector_scan("半导体", date, region="CN", top=5, deep=False)
        │
4. Rich 实时展示：
   ┌─────────────────────────────────┐
   │  🔍 板块全景分析中...            │
   │  📊 正在获取半导体板块成分股...   │
   │  📋 正在生成板块全景报告...       │
   │  🎯 智能筛选中...                 │
   │  ✅ 筛选出 5 支候选股             │
   │                                  │
   │  短名单:                         │
   │  1. 688256.SS 寒武纪              │
   │  2. 603986.SS 兆易创新            │
   │  3. 688008.SS 澜起科技            │
   └─────────────────────────────────┘
        │
5. 最终展示板块全景报告 + 筛选结果
```

### CN vs US 入口统一

CLI 对 CN 和 US 使用同一套命令，底层根据 `--region` 参数自动路由数据和 prompt：

| --region | 数据源 | 板块列表 | 成分股 |
|----------|--------|---------|--------|
| CN | akshare | 东方财富 ~90 行业 / ~400 概念 | `stock_board_*_cons_em()` |
| US | yfinance | 11 个 GICS 行业 | `Sector.top_companies` |

---

## 10. 文件变更清单

### 新增文件

| 文件 | 说明 |
|------|------|
| `tradingagents/agents/utils/sector_tools.py` | 4 个板块数据 `@tool` |
| `tradingagents/dataflows/akshare_sector.py` | akshare 板块 API 封装 |
| `tradingagents/dataflows/yfinance_sector.py` | yfinance Sector/Industry API 封装 |
| `tradingagents/agents/analysts/sector_analyst.py` | Sector Overview + Screening + Comparison 三个 Agent |
| `tradingagents/graph/sector_graph.py` | Sector Graph 搭建（`SectorGraphSetup`） |

### 修改文件

| 文件 | 变更范围 | 说明 |
|------|---------|------|
| `tradingagents/dataflows/interface.py` | +30 行 | 注册 sector_data category + akshare/yfinance 双 vendor |
| `tradingagents/agents/utils/agent_utils.py` | +5 行 | 导出新的 sector tools |
| `tradingagents/agents/__init__.py` | +5 行 | 导出新 Agent factory 函数 |
| `tradingagents/agents/utils/agent_states.py` | +25 行 | 新增 `SectorScanState` + `BoardClassification` |
| `tradingagents/agents/schemas.py` | +80 行 | 新增 `ScreeningResult`、`SectorComparisonReport` 等 schema |
| `tradingagents/graph/conditional_logic.py` | +10 行 | 新增 `should_continue_sector` |
| `tradingagents/graph/trading_graph.py` | +100 行 | 新增 `sector_scan()` + `resolve_board_name()` + SectorGraphSetup 初始化 |
| `tradingagents/default_config.py` | +10 行 | 新增 sector scan 配置 + akshare vendor 配置 |
| `cli/main.py` | +60 行 | 新增 `sector-scan` CLI 命令 + 板块名模糊匹配 |
| `pyproject.toml` | +1 行 | 新增 `akshare` 依赖 |

---

## 11. 实现路径

### 建议分 3 个 Phase 实现

#### Phase A：akshare 数据层 + 板块全景（1-2 天）

```
实现顺序:
 1. pyproject.toml              ← 添加 akshare 依赖
 2. akshare_sector.py           ← akshare 板块 API 封装 (4 个函数)
 3. yfinance_sector.py          ← yfinance Sector/Industry 封装
 4. interface.py 修改            ← 注册 sector_data 双 vendor
 5. sector_tools.py             ← @tool 包装 (get_board_components 等)
 6. default_config.py 修改       ← sector scan 配置项
 7. schemas.py 修改              ← ScreeningResult schema
 8. agent_states.py 修改         ← SectorScanState
 9. sector_analyst.py           ← Sector Overview Agent (仅此一个，先跑通)
10. sector_graph.py             ← 最小 Graph (Sector Overview → END)
11. conditional_logic.py 修改    ← should_continue_sector
12. trading_graph.py 修改        ← sector_scan() 方法 (仅 Phase 1，无 deep)
13. CLI 修改                    ← sector-scan 命令 (仅 --no-deep)
```

**里程碑**：`tradingagents sector-scan --region CN "半导体"` 输出板块全景报告。

#### Phase B：筛选 + 对比 Agent（1 天）

```
实现顺序:
 1. sector_analyst.py        ← Screening Agent + Comparison Agent
 2. sector_graph.py          ← 扩展 Graph 加后两个节点
 3. schemas.py 修改           ← SectorComparisonReport schema
 4. trading_graph.py 修改     ← 扩展 sector_scan()

# 此时不需要 Phase 3 (deep analysis)
# 筛选基于 akshare 返回的成分股指标 + LLM 综合判断
```

**里程碑**：`tradingagents sector-scan "半导体"` 输出板块全景 + 短名单 + 排序。

#### Phase C：深度分析串联 + CLI 完善（1 天）

```
实现顺序:
 1. trading_graph.py 修改     ← Phase 3: 循环调用 propagate()
 2. trading_graph.py 修改     ← Phase 4: comparison prompt + LLM call
 3. CLI 修改                 ← 支持 --deep、进度展示、板块名模糊匹配
 4. 端到端测试               ← --region CN "半导体" --top 3 --deep
```

**里程碑**：完整流水线 — 板块全景 → 3 支候选 → 逐支深度分析 → 横向排序 → 最终推荐。

#### v2 增强：申万行业 + 板块指数（后续）

```
 1. akshare_sector.py        ← 新增申万行业接口
 2. sector_tools.py          ← 新增 get_board_index_trend / get_board_fund_flow
 3. CLI 修改                 ← --classification sw 支持
```

---

## 12. 风险与缓解

| 风险 | 严重程度 | 缓解措施 |
|------|---------|---------|
| **akshare 依赖重** — 50+ 传递依赖 | 🟡 中等 | 全部纯 Python 包，无系统依赖；`pyproject.toml` 显式声明 |
| **东方财富 API 不稳定** — 可能改版/反爬 | 🟡 中等 | 通过 `route_to_vendor` 的 fallback chain 机制；CN 失败后降级为 yfinance |
| **LLM token 消耗大** — Phase 3 多股全 pipeline | 🟡 中等 | `--top 3` 默认；`--no-deep` 模式跳过；未来可并行 |
| **Screening Agent 幻觉** — LLM 编造不存在的 ticker | 🔴 严重 | 强制 ticker 必须是工具返回列表中的；schema 校验 |
| **Phase 3 耗时长** — 3 股 × 60s = 3 min | 🟢 低 | `sector_scan_concurrency` 可配并行；用户可见进度条 |
| **用户输入模糊板块名** — "汽车" 可能匹配多个板块 | 🟡 中等 | CLI 层 fuzzy match → 多候选时交互选择 |

---

## 13. 后续扩展方向

1. **定时板块轮动** — Cron 自动扫描全部板块，输出每周轮动建议
2. **跨板块对比** — 同时分析 2-3 个板块，推荐超配/低配
3. **自定义筛选条件** — CLI `--filter "pe<20,roe>15%,div_yield>2%"`
4. **板块 ETF 推荐** — 最终推荐不仅有个股，还有相关 ETF
5. **历史回测** — 复用 `_resolve_benchmark` + `TradingMemoryLog` 做板块扫描的 alpha 归因
6. **申万行业全量支持** — 31 个一级行业 + 134 个二级行业 + 346 个三级行业
