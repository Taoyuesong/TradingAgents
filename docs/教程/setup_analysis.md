# setup.py 逐行解析

> 文件位置：`tradingagents/graph/setup.py` | 173 行 | 1 个类 `GraphSetup`
>
> 配套文件：`tradingagents/graph/analyst_execution.py` | 141 行 | 分析师执行计划

这两个文件合在一起，是 TradingAgents 的**施工图纸**——用 LangGraph 的 `StateGraph` 把 12 个 Agent 节点串成一张有向图。

---

## 目录

1. [类定位：一张可以动态裁剪的施工图纸](#一类定位一张可以动态裁剪的施工图纸)
2. [分析师节点规范 `AnalystNodeSpec`](#二分析师节点规范-analystnodespec)
3. [初始化 `GraphSetup.__init__`](#三初始化-graphsetup__init__)
4. [`setup_graph` 全景：六个阶段搭一张图](#四setup_graph-全景六个阶段搭一张图)
5. [阶段一：构建分析师执行计划](#五阶段一构建分析师执行计划)
6. [阶段二：创建 Agent 节点](#六阶段二创建-agent-节点)
7. [阶段三：添加节点到图](#七阶段三添加节点到图)
8. [阶段四：分析师链路串联](#八阶段四分析师链路串联)
9. [阶段五：研究员辩论循环](#九阶段五研究员辩论循环)
10. [阶段六：风控辩论循环](#十阶段六风控辩论循环)
11. [完整图结构可视化](#十一完整图结构可视化)
12. [analyst_execution.py 补充解析](#十二analyst_executionpy-补充解析)
13. [设计要点总结](#十三设计要点总结)

---

## 一、类定位：一张可以动态裁剪的施工图纸

```python
class GraphSetup:
    """Handles the setup and configuration of the agent graph."""
```

如果说 `trading_graph.py` 是总指挥，那 `GraphSetup` 就是**总工程师**——它只负责一件事：根据你选择了哪几个分析师，搭出一张正确的 LangGraph 图。

图的核心流程可以简化为三个"循环段"：

```
[分析师1 → 分析师2 → 分析师3 → 分析师4]
                ↓
        [多头 ⟷ 空头 辩论循环]
                ↓
            [交易员]
                ↓
    [激进 ⟷ 保守 ⟷ 中立 风控循环]
                ↓
            [风控经理]
                ↓
               END
```

---

## 二、分析师节点规范 `AnalystNodeSpec`

在深入 `setup.py` 之前，必须先理解 `analyst_execution.py` 中定义的数据结构：

```python
@dataclass(frozen=True)
class AnalystNodeSpec:
    key: str             # "market" | "social" | "news" | "fundamentals"
    agent_node: str      # 图中 Agent 节点的名字，如 "Market Analyst"
    clear_node: str      # 图中清除消息节点的名字，如 "Msg Clear Market"
    tool_node: str       # 图中工具节点的名字，如 "tools_market"
    report_key: str      # 报告在 state 中的 key，如 "market_report"
```

这四个分析师在代码中是**完全对称**的——每个分析师都有相同结构的三节点组合：

```
┌────────────────┐     tool_calls?    ┌──────────────┐
│  Xxx Analyst   │ ────────────────→  │  tools_xxx   │
│   (agent_node) │                    │  (tool_node)  │
└────────────────┘                    └──────────────┘
        │ 无 tool_calls                      │
        ▼                                    │
┌────────────────┐                            │
│  Msg Clear Xxx │  ←────────────────────────┘
│   (clear_node) │    工具执行完回到 Agent
└────────────────┘
        │
        ▼  进入下一个分析师
```

预定义的四个规范：

```python
ANALYST_NODE_SPECS: dict[str, AnalystNodeSpec] = {
    "market": AnalystNodeSpec(
        key="market",
        agent_node="Market Analyst",
        clear_node="Msg Clear Market",
        tool_node="tools_market",
        report_key="market_report",
    ),
    "social": AnalystNodeSpec(
        key="social",
        agent_node="Sentiment Analyst",
        clear_node="Msg Clear Sentiment",
        tool_node="tools_social",
        report_key="sentiment_report",
    ),
    "news": AnalystNodeSpec(
        key="news",
        agent_node="News Analyst",
        clear_node="Msg Clear News",
        tool_node="tools_news",
        report_key="news_report",
    ),
    "fundamentals": AnalystNodeSpec(
        key="fundamentals",
        agent_node="Fundamentals Analyst",
        clear_node="Msg Clear Fundamentals",
        tool_node="tools_fundamentals",
        report_key="fundamentals_report",
    ),
}
```

> **注意**：`social` 的 key 和 agent_node 名称不一致——key 是 `"social"`（向后兼容），但节点名称是 `"Sentiment Analyst"`（因为 v0.2.5 把社交媒体分析师重命名为情绪分析师，现在它的数据源包括新闻 + StockTwits + Reddit）。

---

## 三、初始化 `GraphSetup.__init__`

```python
class GraphSetup:
    def __init__(
        self,
        quick_thinking_llm: Any,         # 快速 LLM（用于分析师、研究员、风控）
        deep_thinking_llm: Any,          # 深度 LLM（用于研究主管、风控经理）
        tool_nodes: dict[str, ToolNode], # 四个 ToolNode 的字典
        conditional_logic: ConditionalLogic,  # 路由判断逻辑
        analyst_concurrency_limit: int = 1,   # 分析师并发数（未来扩展用）
    ):
```

五个依赖全部通过构造函数注入——`GraphSetup` 自己不创建任何对象，只做编排。

> **LLM 分配策略**：
> - `quick_thinking_llm` → 分析师（4个）、研究员（2个）、交易员（1个）、风控辩论（3个）
> - `deep_thinking_llm` → 研究主管（1个）、风控经理（1个）
>
> 只有最关键的两个裁判角色才用深度模型，其他 10 个角色用快速模型。这是成本控制的核心策略。

---

## 四、`setup_graph` 全景：六个阶段搭一张图

```python
def setup_graph(self, selected_analysts=("market", "social", "news", "fundamentals")):
```

入参只有一个：你想启用哪几个分析师。默认全开。下面按六个阶段拆卸这个方法。

---

## 五、阶段一：构建分析师执行计划

```python
plan = build_analyst_execution_plan(
    selected_analysts,
    concurrency_limit=self.analyst_concurrency_limit,
)
```

这一步把用户选择的字符串列表（如 `("market", "sentiment", "fundamentals")`）转换成结构化的 `AnalystExecutionPlan`：

```python
AnalystExecutionPlan(
    specs=[
        AnalystNodeSpec(key="market", agent_node="Market Analyst", ...),
        AnalystNodeSpec(key="social", agent_node="Sentiment Analyst", ...),
        AnalystNodeSpec(key="fundamentals", agent_node="Fundamentals Analyst", ...),
    ],
    concurrency_limit=1,
)
```

这个 plan 是后续所有操作的依据——图里有几个分析师节点、它们的名字是什么、顺序如何，全部从 plan 读取。

---

## 六、阶段二：创建 Agent 节点

```python
analyst_factories = {
    "market": lambda: create_market_analyst(self.quick_thinking_llm),
    "social": lambda: create_sentiment_analyst(self.quick_thinking_llm),
    "news": lambda: create_news_analyst(self.quick_thinking_llm),
    "fundamentals": lambda: create_fundamentals_analyst(self.quick_thinking_llm),
}
```

这里用了一个重要的设计模式——**工厂函数字典**。注意是 `lambda: create_xxx(...)` 而不是 `create_xxx(...)`。这意味着 LLM 实例是在遍历 plan 时按需创建的，而不是在定义字典时全部创建。

```python
# 创建研究员和裁判节点（注意：研究主管和风控经理用深度 LLM）
bull_researcher_node = create_bull_researcher(self.quick_thinking_llm)
bear_researcher_node = create_bear_researcher(self.quick_thinking_llm)
research_manager_node = create_research_manager(self.deep_thinking_llm)  # ← 深度 LLM
trader_node = create_trader(self.quick_thinking_llm)

# 创建风控节点
aggressive_analyst = create_aggressive_debator(self.quick_thinking_llm)
neutral_analyst = create_neutral_debator(self.quick_thinking_llm)
conservative_analyst = create_conservative_debator(self.quick_thinking_llm)
portfolio_manager_node = create_portfolio_manager(self.deep_thinking_llm)  # ← 深度 LLM
```

每个 `create_xxx()` 工厂函数返回一个**节点函数** `fn(state) -> dict`，可以直接注册到 LangGraph 的 `StateGraph` 中。

---

## 七、阶段三：添加节点到图

```python
workflow = StateGraph(AgentState)

# 添加分析师的三节点组
for spec in plan.specs:
    workflow.add_node(spec.agent_node, analyst_factories[spec.key]())
    workflow.add_node(spec.clear_node, create_msg_delete())
    workflow.add_node(spec.tool_node, self.tool_nodes[spec.key])

# 添加其他节点
workflow.add_node("Bull Researcher", bull_researcher_node)
workflow.add_node("Bear Researcher", bear_researcher_node)
workflow.add_node("Research Manager", research_manager_node)
workflow.add_node("Trader", trader_node)
workflow.add_node("Aggressive Analyst", aggressive_analyst)
workflow.add_node("Neutral Analyst", neutral_analyst)
workflow.add_node("Conservative Analyst", conservative_analyst)
workflow.add_node("Portfolio Manager", portfolio_manager_node)
```

如果你选了 4 个分析师，图里总共会有 **4×3 + 8 = 20 个节点**：

| 分类 | 节点数 | 节点列表 |
|------|--------|----------|
| 分析师 Agent | 4 | Market / Sentiment / News / Fundamentals Analyst |
| 消息清除 | 4 | Msg Clear Market / Sentiment / News / Fundamentals |
| 工具节点 | 4 | tools_market / tools_social / tools_news / tools_fundamentals |
| 研究员 | 2 | Bull Researcher / Bear Researcher |
| 裁判 | 2 | Research Manager / Portfolio Manager |
| 交易员 | 1 | Trader |
| 风控 | 3 | Aggressive / Neutral / Conservative Analyst |

---

## 八、阶段四：分析师链路串联（最精妙的部分）

```python
# 1. 入口：从 START 到第一个分析师
workflow.add_edge(START, plan.specs[0].agent_node)

# 2. 逐个分析师串联
for i, spec in enumerate(plan.specs):
    current_analyst = spec.agent_node
    current_tools = spec.tool_node
    current_clear = spec.clear_node

    # 2a. Agent → 条件边 → tools 或 clear
    workflow.add_conditional_edges(
        current_analyst,
        getattr(self.conditional_logic, f"should_continue_{spec.key}"),
        [current_tools, current_clear],
    )
    # 2b. tools → Agent（工具执行完回到 Agent 继续分析）
    workflow.add_edge(current_tools, current_analyst)

    # 2c. clear → 下一个分析师 或 → Bull Researcher
    if i < len(plan.specs) - 1:
        workflow.add_edge(current_clear, plan.specs[i + 1].agent_node)
    else:
        workflow.add_edge(current_clear, "Bull Researcher")
```

### 这段代码逐行解读

**第 2a 行：条件边**

```python
workflow.add_conditional_edges(
    current_analyst,
    getattr(self.conditional_logic, f"should_continue_{spec.key}"),
    [current_tools, current_clear],
)
```

`getattr(self.conditional_logic, f"should_continue_{spec.key}")` 会动态获取 `should_continue_market` / `should_continue_social` / `should_continue_news` / `should_continue_fundamentals` 中的一个。

条件函数判断 LLM 的返回消息里是否包含 `tool_calls`：
- 有 → 路由到 `tools_xxx`（执行工具）
- 没有 → 路由到 `Msg Clear Xxx`（清除消息，写入报告）

**第 2b 行：工具循环边**

```python
workflow.add_edge(current_tools, current_analyst)
```

这是一条**固定边**（不是条件边）。工具执行完毕后，**必然**回到 Agent 节点。Agent 可能会再次发起工具调用，形成循环：

```
Agent ──(有 tool_calls)──→ Tools ──→ Agent ──(有 tool_calls)──→ Tools ──→ Agent
                                                                              │
                                                              (无 tool_calls) │
                                                                              ▼
                                                                         Msg Clear
```

这就是工具调用的"自动循环"机制——LLM 决定调几次工具都是自由的，直到它觉得数据够了，输出纯文本报告。

**第 2c 行：串联与出口**

```python
if i < len(plan.specs) - 1:
    workflow.add_edge(current_clear, plan.specs[i + 1].agent_node)  # 还有下一个分析师
else:
    workflow.add_edge(current_clear, "Bull Researcher")              # 最后一个 → 进入辩论
```

这是一个**动态链路**——只串你选的分析师。如果你选了 3 个，就不会创建到第 4 个分析师的边。

### 4 个分析师全选时的链路可视化

```
START
  │
  ▼
Market Analyst ──(tool_calls?)──→ tools_market ──→ Market Analyst
  │ (无)                                              ↑
  ▼                                                   │
Msg Clear Market ─────────────────────────────────────┘
  │
  ▼
Sentiment Analyst ──(tool_calls?)──→ tools_social ──→ Sentiment Analyst
  │ (无)                                                ↑
  ▼                                                     │
Msg Clear Sentiment ────────────────────────────────────┘
  │
  ▼
News Analyst ──(tool_calls?)──→ tools_news ──→ News Analyst
  │ (无)                                          ↑
  ▼                                               │
Msg Clear News ───────────────────────────────────┘
  │
  ▼
Fundamentals Analyst ──(tool_calls?)──→ tools_fundamentals ──→ Fundamentals Analyst
  │ (无)                                                          ↑
  ▼                                                               │
Msg Clear Fundamentals ───────────────────────────────────────────┘
  │
  ▼
Bull Researcher
```

---

## 九、阶段五：研究员辩论循环

```python
# Bull Researcher 的条件边
workflow.add_conditional_edges(
    "Bull Researcher",
    self.conditional_logic.should_continue_debate,
    {
        "Bear Researcher": "Bear Researcher",    # 还没辩论够 → 空头反驳
        "Research Manager": "Research Manager",  # 轮次到了 → 裁判裁决
    },
)
# Bear Researcher 的条件边（完全对称）
workflow.add_conditional_edges(
    "Bear Researcher",
    self.conditional_logic.should_continue_debate,
    {
        "Bull Researcher": "Bull Researcher",    # 还没辩论够 → 多头反驳
        "Research Manager": "Research Manager",  # 轮次到了 → 裁判裁决
    },
)

workflow.add_edge("Research Manager", "Trader")
```

辩论循环的可视化：

```
Bull Researcher
  │
  ├──(count < max*2)──→ Bear Researcher
  │                        │
  │                        ├──(count < max*2)──→ Bull Researcher  ← 循环
  │                        │
  │                        └──(count >= max*2)──→ Research Manager
  │
  └──(count >= max*2)──→ Research Manager
                              │
                              ▼
                            Trader
```

`should_continue_debate` 的判断逻辑（在 `conditional_logic.py` 中）：

```python
def should_continue_debate(self, state):
    count = state["investment_debate_state"]["count"]
    if count >= 2 * self.max_debate_rounds:
        return "Research Manager"     # 辩论够了
    elif current_response.startswith("Bull"):
        return "Bear Researcher"      # 多头刚说完，轮到空头
    else:
        return "Bull Researcher"      # 空头刚说完，轮到多头
```

`count` 是发言总次数，每轮 Bull 和 Bear 各说一次，所以上限是 `max_debate_rounds * 2`。

---

## 十、阶段六：风控辩论循环

```python
workflow.add_edge("Trader", "Aggressive Analyst")

# 激进 → 保守 或 → 风控经理
workflow.add_conditional_edges(
    "Aggressive Analyst",
    self.conditional_logic.should_continue_risk_analysis,
    {
        "Conservative Analyst": "Conservative Analyst",
        "Portfolio Manager": "Portfolio Manager",
    },
)
# 保守 → 中立 或 → 风控经理
workflow.add_conditional_edges(
    "Conservative Analyst",
    self.conditional_logic.should_continue_risk_analysis,
    {
        "Neutral Analyst": "Neutral Analyst",
        "Portfolio Manager": "Portfolio Manager",
    },
)
# 中立 → 激进 或 → 风控经理
workflow.add_conditional_edges(
    "Neutral Analyst",
    self.conditional_logic.should_continue_risk_analysis,
    {
        "Aggressive Analyst": "Aggressive Analyst",
        "Portfolio Manager": "Portfolio Manager",
    },
)

workflow.add_edge("Portfolio Manager", END)
```

风控辩论是**三方轮转循环**，可视化：

```
Trader
  │
  ▼
Aggressive Analyst
  ├──(count < max*3)──→ Conservative Analyst
  │                        ├──(count < max*3)──→ Neutral Analyst
  │                        │                        ├──(count < max*3)──→ Aggressive  ← 循环
  │                        │                        │
  │                        │                        └──(count >= max*3)──→ Portfolio Manager
  │                        │
  │                        └──(count >= max*3)──→ Portfolio Manager
  │
  └──(count >= max*3)──→ Portfolio Manager
                              │
                              ▼
                             END
```

三方轮转顺序固定：`Aggressive → Conservative → Neutral → Aggressive → ...`

每个角色都能在辩论够轮次后直接跳到 Portfolio Manager——所以不要求三方都发言同样的次数。只要总次数 `count >= 3 * max_risk_discuss_rounds`，当前发言人就可以直接跳到裁判。

最后一条边 `Portfolio Manager → END` 标志整个图的终点。

---

## 十一、完整图结构可视化

```
                               START
                                 │
                                 ▼
┌────────────────────────────────────────────────────────────────────┐
│                        分析师段（可裁剪）                            │
│                                                                    │
│  Market Analyst ←──→ tools_market  ──→ Msg Clear Market            │
│        │                                                           │
│        ▼                                                           │
│  Sentiment Analyst ←──→ tools_social  ──→ Msg Clear Sentiment      │
│        │                                                           │
│        ▼                                                           │
│  News Analyst ←──→ tools_news  ──→ Msg Clear News                  │
│        │                                                           │
│        ▼                                                           │
│  Fundamentals Analyst ←──→ tools_fundamentals  ──→ Msg Clear Fund. │
└────────────────────────────────────────────────────────────────────┘
                                 │
                                 ▼
┌──────────────────────────────────────┐
│           研究员辩论段（二方对立）       │
│                                      │
│  Bull Researcher ←─────→ Bear Researcher
│        │                      │       │
│        └──→ Research Manager ←┘       │
└──────────────────────────────────────┘
                 │
                 ▼
            ┌─────────┐
            │  Trader  │
            └─────────┘
                 │
                 ▼
┌──────────────────────────────────────────────────┐
│              风控辩论段（三方制衡）                  │
│                                                  │
│  Aggressive ──→ Conservative ──→ Neutral         │
│      ↑                              │            │
│      └──────────────────────────────┘            │
│      │         │                    │            │
│      └─────────┼──→ Portfolio Manager ←─────────┘│
└──────────────────────────────────────────────────┘
                 │
                 ▼
                END
```

---

## 十二、analyst_execution.py 补充解析

### 12.1 `build_analyst_execution_plan()`

```python
def build_analyst_execution_plan(
    selected_analysts: Iterable[str],
    concurrency_limit: int = 1,
) -> AnalystExecutionPlan:
    if concurrency_limit < 1:
        raise ValueError("analyst concurrency limit must be >= 1")

    specs: list[AnalystNodeSpec] = []
    for analyst_key in selected_analysts:
        spec = ANALYST_NODE_SPECS.get(analyst_key)
        if spec is None:
            raise ValueError(f"unknown analyst key: {analyst_key}")
        specs.append(spec)

    if not specs:
        raise ValueError("at least one analyst must be selected")

    return AnalystExecutionPlan(specs=specs, concurrency_limit=concurrency_limit)
```

校验逻辑：
1. `concurrency_limit` 必须 ≥ 1
2. 每个 key 必须在 `ANALYST_NODE_SPECS` 中存在
3. 至少要选 1 个分析师

`concurrency_limit` 目前固定为 1（当前版本是串行），但架构上已为未来的并行分析师做好了准备。

### 12.2 `AnalystWallTimeTracker`

这是一个辅助工具，用于在 CLI 模式下追踪每个分析师的**实际耗时**：

```python
class AnalystWallTimeTracker:
    def mark_started(self, analyst_key, started_at=None):
        # 记录开始时间

    def mark_completed(self, analyst_key, completed_at=None):
        # 记录结束时间，计算耗时

    def format_summary(self):
        # 输出："Market 12.3s | Sentiment 8.7s | News 15.2s | Fundamentals 6.1s"
```

它通过检测 `chunk` 中是否出现了 `report_key`（如 `market_report`）来判断一个分析师是否完成了。

---

## 十三、设计要点总结

### 13.1 核心设计模式

| 模式 | 代码位置 | 说明 |
|------|----------|------|
| **工厂模式** | `analyst_factories` 字典 | 用 lambda 延迟创建 Agent 节点 |
| **策略模式** | 条件函数 `should_continue_xxx` | 每个分析师有独立的路由策略 |
| **Template Method** | `setup_graph` | 无论选哪些分析师，图的搭建步骤固定 |
| **数据驱动** | `AnalystNodeSpec` + `plan` | 图结构不硬编码，而是从规范数据中生成 |
| **动态方法名** | `getattr(self.conditional_logic, f"should_continue_{spec.key}")` | 用字符串拼接替代 if/elif 链 |

### 13.2 三大循环模式对比

| 循环 | 参与者 | 轮换方式 | 上限判断 |
|------|--------|----------|----------|
| 工具调用循环 | Agent ⟷ Tools | Agent → Tools → Agent | LLM 自主决定（无 tool_calls 即退出） |
| 研究员辩论 | Bull ⟷ Bear | 交替发言 | `count >= 2 * max_debate_rounds` |
| 风控辩论 | Aggressive→Conservative→Neutral | 三方轮转 | `count >= 3 * max_risk_discuss_rounds` |

### 13.3 图的可裁剪性

`setup_graph` 的所有图结构都基于 `plan.specs` 动态生成，所以你可以：

```python
# 只用 2 个分析师（跳过新闻和情绪）
setup_graph(selected_analysts=("market", "fundamentals"))

# 只用 1 个分析师（极简模式）
setup_graph(selected_analysts=("market",))

# 自定义顺序（先看基本面再看技术面）
setup_graph(selected_analysts=("fundamentals", "market", "news"))
```

图的边会**自动适配**——不需要改任何代码。

### 13.4 LLM 分配策略

```
quick_thinking_llm (V4 Flash / 快速模型)
  ├── 4 个分析师（数据采集、写报告）
  ├── 2 个研究员（辩论发言）
  ├── 1 个交易员（制定方案）
  └── 3 个风控辩论（风险评估）

deep_thinking_llm (V4 Pro / 深度模型)
  ├── 1 个研究主管（裁判辩论结果）
  └── 1 个风控经理（最终裁决）
```

**8:2 原则**：80% 的角色用快速模型，20% 的关键决策角色用深度模型。这是整个项目成本控制的核心。

---

> **下一步建议**：读 `conditional_logic.py`（74 行，6 个条件函数，整个图的路由逻辑），或挑一个 Agent 文件精读（推荐从 `bull_researcher.py` 开始，仅 62 行，是辩论型 Agent 的典范）。
