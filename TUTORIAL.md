# TradingAgents 从零到精通：架构、原理与实战教程

> 适用于：了解 Agent 基本概念、接触过 LangChain，想深入理解多智能体金融分析框架的开发者

---

## 目录

1. [项目全景：一句话理解 TradingAgents](#1-项目全景一句话理解-tradingagents)
2. [核心架构：三层设计](#2-核心架构三层设计)
3. [Graph 编排：LangGraph 状态图详解](#3-graph-编排langgraph-状态图详解)
4. [Agent 详解：每个角色如何工作](#4-agent-详解每个角色如何工作)
5. [数据流：从股票代码到交易决策](#5-数据流从股票代码到交易决策)
6. [辩论机制：多智能体协作的核心](#6-辩论机制多智能体协作的核心)
7. [实战：修改和扩展项目](#7-实战修改和扩展项目)
8. [附录：关键文件索引](#8-附录关键文件索引)

---

## 1. 项目全景：一句话理解 TradingAgents

**TradingAgents 是一个模拟真实交易公司内部决策流程的多智能体系统。**

想象一家专业交易公司的晨会场景：

```
8:00  分析师团队各自研究 → 出四份独立报告
9:00  多头研究员 vs 空头研究员 → 辩论
9:30  研究主管裁定方向 → 形成投资计划
9:45  交易员制定具体买卖方案
10:00 激进/保守/中立风控 → 三方辩论
10:15 风控经理拍板 → 最终决策（买入/持有/卖出）
```

TradingAgents 用 **LLM 驱动的 Agent** 来扮演上面每一个角色，用 **LangGraph** 编排整个流程。

### 1.1 一分钟跑通

```bash
cd /home/work/work/TradingAgents
source .venv/bin/activate
tradingagents
# 输入股票代码、日期、选择模型，自动完成全流程分析
```

### 1.2 一句话总结每个文件的作用

| 文件/目录 | 作用 |
|-----------|------|
| `tradingagents/graph/trading_graph.py` | **总指挥**：初始化所有组件、编排全流程 |
| `tradingagents/graph/setup.py` | **图纸**：用 LangGraph 把 Agent 节点串成流程图 |
| `tradingagents/graph/conditional_logic.py` | **红绿灯**：决定图里的"下一站去哪" |
| `tradingagents/agents/analysts/` | **分析师四人组**：市场/情绪/新闻/基本面 |
| `tradingagents/agents/researchers/` | **辩论正反方**：多头 🆚 空头 |
| `tradingagents/agents/trader/` | **交易员**：把研究转化为具体买卖方案 |
| `tradingagents/agents/risk_mgmt/` | **风控三人组**：激进/保守/中立 |
| `tradingagents/agents/managers/` | **裁判**：研究主管 + 风控经理 |
| `tradingagents/dataflows/` | **数据层**：对接 yfinance/Alpha Vantage/FRED 等 |
| `tradingagents/llm_clients/` | **模型层**：统一的 LLM 调用接口 |
| `tradingagents/agents/utils/agent_states.py` | **共享内存**：所有 Agent 读写同一份状态 |

---

## 2. 核心架构：三层设计

```
┌──────────────────────────────────────────────────┐
│                   CLI / Python API                │  ← 入口层
│              (cli/main.py / run_test.py)          │
├──────────────────────────────────────────────────┤
│                                                  │
│   ┌──────────┐  ┌──────────┐  ┌──────────────┐  │
│   │  Agents  │  │  Graph   │  │  Dataflows   │  │  ← 核心层
│   │ 智能体角色 │  │ 流程编排  │  │  数据获取     │  │
│   └──────────┘  └──────────┘  └──────────────┘  │
│                                                  │
├──────────────────────────────────────────────────┤
│              LLM Clients (多提供商适配)            │  ← 基础设施层
│         DeepSeek / OpenAI / Anthropic / ...      │
└──────────────────────────────────────────────────┘
```

### 2.1 核心层三个模块的职责

**Agents（智能体层）**：定义了"谁来做"
- 每个 Agent 是一个 Python 函数，接收状态、返回状态更新
- 本质是 "Prompt + LLM + 可选工具/结构化输出"

**Graph（编排层）**：定义了"按什么顺序做"
- 用 LangGraph 的 `StateGraph` 把 Agent 串成有向图
- 控制条件分支（工具调用循环、辩论轮次等）

**Dataflows（数据层）**：提供了"用哪些数据做"
- 统一的数据源商路由（yfinance / Alpha Vantage / FRED）
- 多源商 fallback 机制

### 2.2 理解共享状态（最关键的概念）

整个系统共享一个 `AgentState` 字典，所有 Agent 都读写它：

```python
state = {
    "messages": [...],                    # 对话历史（LangGraph 内置）
    "company_of_interest": "NVDA",        # 分析的股票
    "trade_date": "2026-01-15",          # 分析日期
    "market_report": "",                  # ← 市场分析师写入
    "sentiment_report": "",               # ← 情绪分析师写入
    "news_report": "",                    # ← 新闻分析师写入
    "fundamentals_report": "",            # ← 基本面分析师写入
    "investment_debate_state": {          # ← 研究员辩论时读写
        "bull_history": [...],            # 多头发言记录
        "bear_history": [...],            # 空头发言记录
        "count": 0,                       # 当前第几轮
    },
    "trader_investment_plan": "",         # ← 交易员写入
    "risk_debate_state": {                # ← 风控辩论时读写
        "aggressive_history": [...],
        "conservative_history": [...],
        "neutral_history": [...],
    },
    "final_trade_decision": "",           # ← 风控经理最终写入
}
```

> 💡 **核心思想**：Agent 之间**不直接通信**。市场分析师把报告写入 `state["market_report"]`，研究员从同一个字段读取。`state` 就是所有 Agent 的共享白板。

---

## 3. Graph 编排：LangGraph 状态图详解

### 3.1 完整流程图

```
START
  │
  ▼
┌──────────────┐    有工具调用?     ┌──────────┐
│ 市场分析师Agent │ ──────────────→ │ tools_market│ ← 拉股价、算指标
└──────────────┘                   └──────────┘
  │ 无工具调用                        │
  ▼                                  │
┌──────────┐  ←── 清除消息,          │
│ Msg Clear │      写入market_report  │
└──────────┘                         │
  │                                  │
  ▼                                  │
┌──────────────┐    有工具调用?     ┌──────────┐
│ 情绪分析师Agent │ ──────────────→ │tools_social│ ← 爬Reddit/StockTwits
└──────────────┘                   └──────────┘
  │
  ▼  (同理: 新闻分析师、基本面分析师依次执行)
  
  ▼
┌──────┐    ┌──────┐    轮次到了?   ┌──────────┐
│ 多头  │←──→│ 空头  │ ──────────→ │ 研究主管   │
│研究员 │    │研究员 │              │ (裁判)    │
└──────┘    └──────┘              └──────────┘
                                        │
  ┌──────────┐                          ▼
  │  交易员   │ ←────── 投资计划 ──── 
  └──────────┘
       │
       ▼  交易方案
  ┌────┐  ┌────┐  ┌────┐    轮次到了?   ┌──────────┐
  │激进│←→│保守│←→│中立│ ───────────→  │ 风控经理  │
  │风控│  │风控│  │风控│               │ (最终裁决) │
  └────┘  └────┘  └────┘              └──────────┘
                                            │
                                            ▼
                                    ┌──────────────┐
                                    │  BUY / HOLD  │
                                    │    / SELL    │
                                    └──────────────┘
                                            │
                                            ▼
                                          END
```

### 3.2 核心代码：Graph 是怎么搭起来的

看 `tradingagents/graph/setup.py`，关键逻辑如下：

```python
class GraphSetup:
    def setup_graph(self, selected_analysts):
        # 1. 新建一张空白图纸
        workflow = StateGraph(AgentState)

        # 2. 依次添加分析师节点（你选了哪几个就加哪几个）
        for spec in analyst_plan.specs:
            workflow.add_node(spec.agent_node, analyst_factory())
            workflow.add_node(spec.tool_node, self.tool_nodes[spec.key])
            workflow.add_node(spec.clear_node, create_msg_delete(spec.report_key))

        # 3. 添加辩论和决策节点
        workflow.add_node("Bull Researcher", create_bull_researcher())
        workflow.add_node("Bear Researcher", create_bear_researcher())
        workflow.add_node("Research Manager", create_research_manager())
        # ... Trader, 风控三人组, Portfolio Manager ...

        # 4. 连线！START → 第一个分析师
        workflow.add_edge(START, first_analyst.agent_node)

        # 5. 条件边：工具调用循环
        workflow.add_conditional_edges(
            "Market Analyst",
            self.conditional_logic.should_continue_market,  # ← 判断逻辑
            {"tools_market": "tools_market", "Msg Clear Market": "Msg Clear Market"}
        )

        # 6. 分析师链路串联
        workflow.add_edge("Msg Clear Market", "Sentiment Analyst")
        # ... 依次串接 ...

        # 7. 研究员辩论循环 + 退出条件
        workflow.add_conditional_edges(
            "Bull Researcher",
            self.conditional_logic.should_continue_debate,
            {
                "Bear Researcher": "Bear Researcher",
                "Research Manager": "Research Manager",  # ← 辩论够了就退出
            }
        )

        return workflow.compile()   # ← 编译成可执行的图
```

### 3.3 条件路由：图的"红绿灯"

`conditional_logic.py` 是理解整个流程的关键：

```python
def should_continue_market(self, state):
    """市场分析师说完话后，该走哪条路？"""
    last_message = state["messages"][-1]
    if hasattr(last_message, "tool_calls") and last_message.tool_calls:
        return "tools_market"        # ← 去执行工具调用
    else:
        return "Msg Clear Market"    # ← 分析完了，清场，下一站

def should_continue_debate(self, state):
    """辩论够了吗？"""
    count = state["investment_debate_state"]["count"]
    if count >= 2 * self.max_debate_rounds:
        return "Research Manager"    # ← 够了，让裁判裁决
    elif state["investment_debate_state"]["current_response"].startswith("Bull"):
        return "Bear Researcher"     # ← 多头刚说完，轮到空头
    else:
        return "Bull Researcher"     # ← 空头刚说完，轮到多头
```

---

## 4. Agent 详解：每个角色如何工作

### 4.1 Agent 的通用设计模式

每个 Agent 都遵循相同的代码模式：

```python
def create_xxx_analyst(llm):
    """工厂函数：接收 LLM，返回 Agent 节点函数"""
    
    def agent_node(state):
        # Step 1: 构建 Prompt（从 state 中读取需要的信息）
        prompt = f"""
        你要分析的股票是 {state['company_of_interest']}
        当前日期是 {state['trade_date']}
        {state['instrument_context']}  ← 自动注入的股票身份信息
        """
        
        # Step 2: 调用 LLM
        result = llm.invoke(prompt)     # 普通调用
        # 或者 result = llm_with_tools.invoke(prompt)   # 带工具调用
        # 或者 result = llm_with_structured_output.invoke(prompt)  # 结构化输出
        
        # Step 3: 返回状态更新
        return {"some_report_field": result.content}
    
    return agent_node
```

### 4.2 四类 Agent 对比

项目中有 **四类** Agent，它们的区别在于输入输出方式：

| 类型 | 代表 | 输入 | 输出 | 特点 |
|------|------|------|------|------|
| **工具型** | 市场/新闻/基本面分析师 | Prompt | 写到 `state[report_key]` | LLM 自主决定调用哪些工具 |
| **预取型** | 情绪分析师 | Prompt + 预爬数据 | 结构化对象 `SentimentReport` | 数据在调用 LLM 前就取好了 |
| **辩论型** | 多头/空头/风控三人组 | 所有报告 + 对方发言 | 追加到辩论历史 | 只输出文本，不做工具调用 |
| **裁判型** | 研究主管/风控经理/交易员 | 全部上游输出 | 结构化对象 | 用 `with_structured_output()` |

### 4.3 工具型 Agent 详解：以市场分析师为例

```python
# tradingagents/agents/analysts/market_analyst.py

def create_market_analyst(llm):
    # 1. 准备工具列表
    tools = [get_stock_data, get_indicators, get_verified_market_snapshot]
    llm_with_tools = llm.bind_tools(tools)  # LangChain 标准做法

    def market_analyst_node(state):
        # 2. 构建 prompt
        system_msg = SystemMessage(content="""你是一位专业的市场技术分析师。
        
        可以使用的工具：
        - get_stock_data: 获取历史股价
        - get_indicators: 获取技术指标（RSI, MACD, 布林带, ATR, VWMA等）
        - get_verified_market_snapshot: 获取精确的当前市场快照
        
        请选择最多8个互补的技术指标进行分析。
        """)
        
        human_msg = HumanMessage(content=state["company_of_interest"])
        
        # 3. 调用 LLM（它自己会决定是否调用工具）
        response = llm_with_tools.invoke([system_msg, human_msg] + state["messages"])
        
        # 4. 如果 LLM 决定调工具 → 图的条件边会把 response 路由到 tools_market 节点
        #    工具执行完后回到这里，LLM 拿到数据继续写报告
        #    如果 LLM 不再调工具 → 清除消息，写入 report
        
        return {"messages": [response]}
    
    return market_analyst_node
```

**工具调用的循环机制**是整个设计最精妙的地方：

```
市场分析师节点 ──(有tool_calls)──→ tools_market节点 ──→ 市场分析师节点
       │                                                    ↑
       └──(无tool_calls)──→ Msg Clear节点                     │
                            (写入market_report)              │
                            (清除历史消息)                    │
                            (进入下一个分析师)                 │
```

LangGraph 的 `ToolNode` 自动执行工具调用，把结果以 `ToolMessage` 形式追加到 `messages`，然后 LLM 继续分析。这个过程可以自动循环多次，直到 LLM 觉得数据够了。

### 4.4 预取型 Agent 详解：情绪分析师（最特殊的 Agent）

情绪分析师**不依赖工具调用**——它在调用 LLM 之前就先把数据取好了：

```python
# tradingagents/agents/analysts/sentiment_analyst.py

def create_sentiment_analyst(llm):
    def sentiment_node(state):
        ticker = state["company_of_interest"]
        date = state["trade_date"]
        
        # 1. 预取数据（不经过 LLM，直接调用函数）
        news_list = fetch_yfinance_news(ticker, date, lookback_days=7)
        stocktwits_msgs = fetch_stocktwits_messages(ticker, date, lookback_days=7)
        reddit_posts = fetch_reddit_posts(ticker, date, lookback_days=7)
        
        # 2. 把数据直接拼到 prompt 里
        prompt = f"""
        以下是 {ticker} 近期社交媒体数据：

        ## Yahoo Finance 新闻 ({len(news_list)}条)
        {format_news(news_list)}
        
        ## StockTwits ({len(stocktwits_msgs)}条)
        {format_stocktwits(stocktwits_msgs)}
        
        ## Reddit 讨论 ({len(reddit_posts)}条)
        {format_reddit(reddit_posts)}
        
        请分析市场情绪，输出结构化报告。
        """
        
        # 3. 使用结构化输出
        result = llm.with_structured_output(SentimentReport).invoke(prompt)
        
        # 4. 渲染为 markdown 写入 state
        return {"sentiment_report": render_sentiment_report(result)}
    
    return sentiment_node
```

> 🤔 **为什么情绪分析师不走工具调用路线？** 因为情绪数据源（Reddit/StockTwits）容易 429 限流，如果 LLM 反复调用工具会导致多次请求。预取一次，把数据喂给 LLM 分析一次，效率更高。

### 4.5 辩论型 Agent 详解：以多头研究员为例

```python
# tradingagents/agents/researchers/bull_researcher.py

def create_bull_researcher(llm):
    def bull_node(state):
        # 1. 读取所有分析报告（上游产出）
        debate_state = state["investment_debate_state"]
        reports = {
            "market": state["market_report"],
            "sentiment": state["sentiment_report"],
            "news": state["news_report"],
            "fundamentals": state["fundamentals_report"],
        }
        last_bear_arg = debate_state["bear_history"][-1] if debate_state["bear_history"] else ""
        
        # 2. 构建辩论 prompt
        prompt = f"""
        你是一位多头研究员，你的任务是论证**应该投资** {state['company_of_interest']}。
        
        ## 分析报告
        {format_reports(reports)}
        
        ## 空头刚刚说
        {last_bear_arg}
        
        ## 辩论历史
        {debate_state['history']}
        
        请：
        1. 逐一反驳空头的论点
        2. 提出新的看涨论据
        3. 使用口语化的辩论风格，像真实的交易大厅对话
        """
        
        response = llm.invoke(prompt)
        
        # 3. 更新辩论状态
        return {
            "investment_debate_state": {
                **debate_state,
                "bull_history": debate_state["bull_history"] + [response.content],
                "history": debate_state["history"] + [f"Bull: {response.content}"],
                "current_response": f"Bull: {response.content}",
                "count": debate_state["count"] + 1,
            }
        }
    
    return bull_node
```

空头研究员是完全对称的设计。两者的区别仅在于 prompt 的方向——一个论证"买"，一个论证"不买"。

### 4.6 裁判型 Agent：结构化输出的终极用法

```python
# tradingagents/agents/managers/portfolio_manager.py

def create_portfolio_manager(llm):
    def pm_node(state):
        # 拿到所有上游输出
        context = {
            "research_plan": state["investment_plan"],
            "trader_plan": state["trader_investment_plan"],
            "risk_debate": state["risk_debate_state"],
            "past_memory": state["past_context"],
        }
        
        # 结构化输出：LLM 强制返回指定 JSON schema
        result = llm.with_structured_output(PortfolioDecision).invoke(prompt)
        
        # PortfolioDecision 包含：
        #   rating: Buy | Overweight | Hold | Underweight | Sell
        #   executive_summary: str
        #   investment_thesis: str
        #   price_target: Optional[float]
        #   time_horizon: Optional[str]
        
        return {"final_trade_decision": render_portfolio_decision(result)}
    
    return pm_node
```

结构化输出的好处是**不需要正则解析**——LLM 直接返回 Pydantic 对象，`rating` 字段精确到枚举值。

---

## 5. 数据流：从股票代码到交易决策

### 5.1 一次完整调用的数据链路

```
用户输入 "NVDA"
     │
     ▼
┌─────────────────────────────────────────────┐
│ resolve_instrument_context("NVDA")            │
│   → 调用 yfinance 查公司名：NVIDIA Corp      │
│   → 行业：Semiconductors                     │
│   → 注入到每个 Agent 的 prompt 里             │
│   → 防止 LLM 幻觉（不会把 NVDA 当成其他公司）  │
└─────────────────────────────────────────────┘
     │
     ▼
┌─────────────────────────────────────────────┐
│ 数据源商路由 route_to_vendor()                │
│                                              │
│ get_stock_data("NVDA")                       │
│   → 查配置: data_vendors.core_stock_apis     │
│   → 默认 "yfinance"                          │
│   → 调用 yfinance.Ticker("NVDA").history()   │
│   → 返回 252 行日K数据                       │
│                                              │
│ 如果 yfinance 挂了:                           │
│   → 配置 "yfinance,alpha_vantage"            │
│   → 自动 fallback 到 Alpha Vantage           │
└─────────────────────────────────────────────┘
     │
     ▼
┌─────────────────────────────────────────────┐
│ 四大分析师 并行写入 state                      │
│                                              │
│ state["market_report"]       ← 市场分析师     │
│ state["sentiment_report"]    ← 情绪分析师     │
│ state["news_report"]         ← 新闻分析师     │
│ state["fundamentals_report"] ← 基本面分析师   │
└─────────────────────────────────────────────┘
     │
     ▼
┌─────────────────────────────────────────────┐
│ 辩论：研究员读写 state["investment_debate_state"]│
│                                              │
│ Round 1: Bull 发言 → Bear 反驳 → 计数+2      │
│ Round 2: Bull 发言 → Bear 反驳 → 计数=4      │
│ → 达到 max_debate_rounds*2, 退出循环          │
└─────────────────────────────────────────────┘
     │
     ▼
┌─────────────────────────────────────────────┐
│ 研究主管 写入 state["investment_plan"]        │
│     ↓                                        │
│ 交易员   写入 state["trader_investment_plan"] │
│     ↓                                        │
│ 风控辩论 读写 state["risk_debate_state"]      │
│     ↓                                        │
│ 风控经理 写入 state["final_trade_decision"]   │
└─────────────────────────────────────────────┘
     │
     ▼
┌─────────────────────────────────────────────┐
│ 后处理                                        │
│   1. SignalProcessor 提取评级 (Buy/Hold/Sell) │
│   2. _log_state() 写 JSON 日志到磁盘           │
│   3. TradingMemoryLog 记入决策日志             │
│   4. 下次运行时，reflect_and_remember()       │
│      对比实际收益，写复盘反思                    │
└─────────────────────────────────────────────┘
```

### 5.2 数据源商的路由与 Fallback

`dataflows/interface.py` 的 `route_to_vendor()` 实现了数据源商的优雅降级：

```python
# config["data_vendors"]["core_stock_apis"] = "yfinance,alpha_vantage"
# → 优先用 yfinance，挂了自动换 alpha_vantage

def route_to_vendor(method, *args):
    for vendor in vendor_chain:
        try:
            return vendor_impl(*args)
        except VendorRateLimitError:
            continue        # 限流了，换下一个
        except VendorNotConfiguredError:
            continue        # 没配 key，换下一个
        except NoMarketDataError:
            continue        # 没数据，换下一个
    # 所有源商都挂了
    return "NO_DATA_AVAILABLE"
```

---

## 6. 辩论机制：多智能体协作的核心

### 6.1 为什么需要辩论？

单一 LLM 的分析可能带有偏见（过于乐观/悲观）。通过让**两个持相反立场的 Agent 互相辩驳**，系统能覆盖更多视角，减少盲区。

### 6.2 辩论流程详解

```
         ┌──────────────────┐
         │ 分析报告（4份）    │  ← 上游产出
         └────────┬─────────┘
                  │
    ┌─────────────┴─────────────┐
    │                           │
    ▼                           ▼
┌────────┐                 ┌────────┐
│  多头   │ ──反驳空头──→  │  空头   │
│ 研究员  │ ←──反驳多头──  │ 研究员  │
└────────┘                 └────────┘
    │                           │
    └─────── 轮次到了 ──────────┘
                  │
                  ▼
         ┌──────────────┐
         │   研究主管     │  阅读全部辩论历史，做裁决
         │  (裁判)       │  → 输出 Buy/Overweight/Hold/Underweight/Sell
         └──────────────┘
```

### 6.3 风控辩论：三方博弈

与研究员辩论的二方对立不同，风控是**三方制衡**：

```
交易员方案
    │
    ├──→ 激进风控：全力支持，认为回报远大于风险
    │
    ├──→ 保守风控：强调风险，建议缩小仓位或观望
    │
    └──→ 中立风控：折中观点，指出双方的盲区
    
    ↓ 三方循环辩论
    ↓
风控经理：综合三方意见，最终裁决
```

代码中的轮换逻辑：

```python
def should_continue_risk_analysis(self, state):
    count = state["risk_debate_state"]["count"]
    if count >= 3 * self.max_risk_discuss_rounds:
        return "Portfolio Manager"
    
    speaker = state["risk_debate_state"]["latest_speaker"]
    if speaker == "Aggressive":
        return "Conservative Analyst"    # A → C
    elif speaker == "Conservative":
        return "Neutral Analyst"         # C → N
    else:
        return "Aggressive Analyst"      # N → A
```

### 6.4 记忆系统：让 Agent 从历史中学习

项目有一个精心设计的记忆系统（`TradingMemoryLog`），分两个阶段：

**Phase A — 决策时注入历史**：
```
本次运行前，读取同一股票的历史决策记录
  → 把过去成功/失败的教训注入到 prompt
  → Agent 决策时可以"记住"之前的经验
```

**Phase B — 事后复盘**：
```
下次运行时，先检查上次决策的实际收益
  → 调用 LLM 反思："当时说看好，结果跌了10%，哪里判断错了？"
  → 反思结论永久写入决策日志
  → 再下次运行时，这份反思也会被注入
```

---

## 7. 实战：修改和扩展项目

### 7.1 添加一个新的分析师

假设你想添加一个"政策分析师"来分析政策影响：

**Step 1**：创建 Agent 文件
```python
# tradingagents/agents/analysts/policy_analyst.py

def create_policy_analyst(llm):
    def policy_analyst_node(state):
        prompt = f"""你是政策分析师。
        分析 {state['company_of_interest']} 面临的监管和政策风险。
        """
        response = llm.invoke(prompt)
        return {"policy_report": response.content}
    return policy_analyst_node
```

**Step 2**：在图里注册
```python
# tradingagents/graph/analyst_execution.py
ANALYST_NODE_SPECS["policy"] = AnalystNodeSpec(
    key="policy",
    agent_node="Policy Analyst",
    clear_node="Msg Clear Policy",
    tool_node="tools_policy",
    report_key="policy_report",
)
```

**Step 3**：在 state 里加字段
```python
# tradingagents/agents/utils/agent_states.py
class AgentState(TypedDict):
    # ... 已有字段 ...
    policy_report: str   # ← 新增
```

**Step 4**：运行时选择
```python
ta = TradingAgentsGraph(
    selected_analysts=("market", "social", "news", "fundamentals", "policy"),
    config=config,
)
```

### 7.2 调整辩论深度

```python
config["max_debate_rounds"] = 3       # 研究员辩论3轮（默认1轮）
config["max_risk_discuss_rounds"] = 2 # 风控辩论2轮（默认1轮）
```

### 7.3 切换到本地 Ollama 模型（完全免费）

```bash
# 安装 Ollama 并拉模型
ollama pull qwen3:latest

# 配置
config["llm_provider"] = "ollama"
config["deep_think_llm"] = "qwen3:latest"
config["quick_think_llm"] = "qwen3:latest"
```

### 7.4 分析 A 股的完整配置

```python
config = DEFAULT_CONFIG.copy()
config["llm_provider"] = "deepseek"
config["deep_think_llm"] = "deepseek-v4-pro"
config["quick_think_llm"] = "deepseek-v4-flash"
config["output_language"] = "Chinese"

ta = TradingAgentsGraph(debug=True, config=config)
_, decision = ta.propagate("600519.SS", "2026-01-15")  # 贵州茅台
# 基准自动映射为 000001.SS（上证综指）
```

---

## 8. 附录：关键文件索引

### 8.1 必读文件（按学习顺序）

| 优先级 | 文件 | 说明 |
|--------|------|------|
| ⭐⭐⭐⭐⭐ | `tradingagents/graph/trading_graph.py` | 总指挥，看懂了就理解了全貌 |
| ⭐⭐⭐⭐⭐ | `tradingagents/graph/setup.py` | 图的搭建，理解 Agent 如何串联 |
| ⭐⭐⭐⭐ | `tradingagents/graph/conditional_logic.py` | 路由逻辑，最短但最关键 |
| ⭐⭐⭐⭐ | `tradingagents/agents/utils/agent_states.py` | 状态定义，所有 Agent 的"接口协议" |
| ⭐⭐⭐ | `tradingagents/agents/analysts/market_analyst.py` | 最简单的工具型 Agent 示例 |
| ⭐⭐⭐ | `tradingagents/agents/researchers/bull_researcher.py` | 辩论型 Agent 典范 |
| ⭐⭐⭐ | `tradingagents/agents/managers/portfolio_manager.py` | 结构化输出的最佳实践 |
| ⭐⭐ | `tradingagents/agents/analysts/sentiment_analyst.py` | 预取数据模式 |
| ⭐⭐ | `tradingagents/dataflows/interface.py` | 数据源商路由 |

### 8.2 配置文件

| 文件 | 说明 |
|------|------|
| `tradingagents/default_config.py` | 40+ 可配置项，从模型选择到数据源商 |
| `.env` | API Key + 环境变量覆盖 |
| `pyproject.toml` | 依赖和包元数据 |

### 8.3 项目统计

| 指标 | 数值 |
|------|------|
| 总 Python 文件 | ~60+ |
| Agent 数量 | 12 个独立 Agent |
| 支持 LLM 提供商 | 10+ |
| 支持市场 | 美股/A股/港股/日股/英股/印度/加拿大/澳洲 + 加密货币/外汇/大宗商品 |
| 数据源商 | yfinance + Alpha Vantage + FRED + Polymarket + StockTwits + Reddit |
| 核心依赖 | LangGraph + LangChain + yfinance + backtrader |

---

> 📖 **推荐阅读路线**：先读 `trading_graph.py` 理解全貌 → 再看 `setup.py` 理解图怎么搭 → 然后挑一个 Agent 文件精读 → 最后改 `default_config.py` 跑自己的实验。

> 🔧 **环境信息**：本项目已配置 Python 3.11 + DeepSeek V4，所有依赖就绪，`source .venv/bin/activate && tradingagents` 即可运行。
