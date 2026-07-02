"""Sector / board scanning agents.

Three agent factory functions, each returning a LangGraph-compatible node:

1. ``create_sector_analyst`` — Phase 1: sector overview analysis (uses tools)
2. ``create_screening_analyst`` — Phase 2: stock screening (uses tools)
3. ``create_comparison_analyst`` — Phase 4: cross-comparison & ranking (LLM-only)
"""

from __future__ import annotations

from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

from tradingagents.agents.utils.agent_utils import (
    get_board_components,
    get_board_list,
    get_language_instruction,
)


# ── Phase 1: Sector Overview Agent ──────────────────────────────────────────


def create_sector_analyst(llm):
    """Return a LangGraph node function for sector/board overview analysis.

    The agent calls one or more board-data tools to gather sector-level
    data, then writes a comprehensive overview report.
    """

    def sector_analyst_node(state):
        board_name = state["sector_of_interest"]
        current_date = state["trade_date"]
        region = state.get("region", "CN")
        classification = state.get("classification", "industry")

        board_type = {
            "industry": "行业板块",
            "concept": "概念板块",
            "sw": "申万行业",
        }.get(classification, "行业/板块")

        tools = [
            get_board_components,
            get_board_list,
        ]

        system_message = (
            f"你是一位行业研究策略师。你的任务是对'{board_name}'（{board_type}）"
            f"进行一次全面的板块全景分析。\n\n"
            "使用工具获取板块数据，然后输出一份综合报告，包含以下部分：\n"
            "1. **板块概况**：成分股数量、总市值、近期整体涨跌幅趋势、资金面情况\n"
            "2. **龙头公司**：市值或影响力最大的 TOP 5-10 公司，各自的定位和特色\n"
            "3. **估值与质量**：板块整体 PE/PB 水平、ROE 表现，与历史中枢的对比\n"
            "4. **行业趋势**：宏观政策环境、产业景气度、技术或商业模式变革\n"
            "5. **风险提示**：板块当前面临的主要风险和不确定性\n\n"
            "报告末尾附一份 Markdown 表格，列出 TOP 10 成分股及其关键指标"
            "（代码、名称、最新价、涨跌幅、市值、PE）。\n\n"
            "先调用 get_board_components 获取成分股列表和数据，"
            "如需查看可用的板块全列表可调用 get_board_list。\n\n"
            "重要：如果工具调用返回错误（网络不可达、板块名不存在等），"
            "换一个参数尝试。但如果连续失败，不要反复重试——直接输出"
            "'数据源不可用'并附上错误摘要。"
            + get_language_instruction()
        )

        prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "你是一个有帮助的 AI 助手，和其他助手协作完成任务。"
                    "使用提供的工具来推进分析。如果你无法完全回答，没关系；"
                    "其他助手会用不同的工具在你停止的地方继续。"
                    "你有以下工具可用: {tool_names}.\n{system_message}"
                    "当前日期: {current_date}。板块名称: {board_name}。"
                    f"市场区域: {region}。分类体系: {classification}。",
                ),
                MessagesPlaceholder(variable_name="messages"),
            ]
        )

        prompt = prompt.partial(system_message=system_message)
        prompt = prompt.partial(tool_names=", ".join([t.name for t in tools]))
        prompt = prompt.partial(current_date=current_date)
        prompt = prompt.partial(board_name=board_name)

        chain = prompt | llm.bind_tools(tools)
        result = chain.invoke(state["messages"])

        report = ""
        if len(result.tool_calls) == 0:
            report = result.content

        return {
            "messages": [result],
            "sector_overview_report": report,
        }

    return sector_analyst_node


# ── Phase 2: Screening Agent ────────────────────────────────────────────────


def create_screening_analyst(llm):
    """Return a LangGraph node function for screening stocks within a sector.

    Reads the sector overview report and constituent data, then selects
    3-5 most promising stocks for further deep analysis.
    """

    def screening_analyst_node(state):
        board_name = state["sector_of_interest"]
        current_date = state["trade_date"]
        region = state.get("region", "CN")
        classification = state.get("classification", "industry")
        overview = state.get("sector_overview_report", "")

        tools = [get_board_components]

        system_message = (
            f"你是一位量化选股专家。基于对'{board_name}'的板块全景分析，"
            f"请从成分股中筛选出 3-5 支最值得深入分析的股票。\n\n"
            "筛选维度（按重要性排序）：\n"
            "1. **基本面质量**：ROE 水平、营收/利润增长趋势、行业地位\n"
            "2. **估值合理性**：PE/PB 是否低于或合理于板块均值\n"
            "3. **动量与资金**：近期涨跌幅趋势、成交量配合\n"
            "4. **催化剂**：产品周期、政策利好、行业事件\n\n"
            "必须使用 get_board_components 工具获取最新的成分股数据，"
            "从中选取真实存在的股票代码。每支附 2-3 句筛选理由。\n\n"
            "板块概览摘要（参考）：\n" + overview[:800]
            + get_language_instruction()
        )

        prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "你是一个有帮助的 AI 助手，和其他助手协作完成任务。"
                    "使用提供的工具来推进分析。"
                    "你有以下工具可用: {tool_names}.\n{system_message}"
                    "当前日期: {current_date}。板块名称: {board_name}。"
                    f"市场区域: {region}。分类体系: {classification}。",
                ),
                MessagesPlaceholder(variable_name="messages"),
            ]
        )

        prompt = prompt.partial(system_message=system_message)
        prompt = prompt.partial(tool_names=", ".join([t.name for t in tools]))
        prompt = prompt.partial(current_date=current_date)
        prompt = prompt.partial(board_name=board_name)

        chain = prompt | llm.bind_tools(tools)
        result = chain.invoke(state["messages"])

        report = ""
        if len(result.tool_calls) == 0:
            report = result.content

        return {
            "messages": [result],
            "screening_report": report,
        }

    return screening_analyst_node


# ── Phase 4: Comparison & Ranking Agent ─────────────────────────────────────


def create_comparison_analyst(llm):
    """Return a node function for cross-comparing deep-analyzed stocks.

    This agent does NOT use tools — it reads per-stock analysis results
    from the state and produces a comparative ranking via a single LLM
    call.
    """

    def comparison_analyst_node(state):
        board_name = state["sector_of_interest"]
        region = state.get("region", "CN")
        per_stock = state.get("per_stock_results", [])
        past_context = state.get("sector_past_context", "")

        if not per_stock:
            return {
                "comparison_report": (
                    "No per-stock analysis results available for comparison. "
                    "Run Phase 3 (deep analysis) first."
                ),
            }

        # Build a prompt summarising all per-stock analyses
        stock_summaries = []
        for s in per_stock:
            ticker = s.get("ticker", "?")
            name = s.get("name", "")
            rating = s.get("rating", "n/a")
            thesis = s.get("thesis", s.get("final_decision", ""))[:400]
            stock_summaries.append(
                f"### {ticker} ({name})\n"
                f"**评级**: {rating}\n"
                f"**分析摘要**: {thesis}\n"
            )

        # Prepend past sector scan reflections when available
        past_block = ""
        if past_context:
            past_block = (
                f"## 历史板块扫描复盘\n{past_context}\n\n"
                f"以上是过去对'{board_name}'板块的扫描复盘。"
                f"请借鉴这些经验教训来完善本次横向对比。\n\n"
            )

        prompt = (
            f"你是一位组合策略师。以下是同一板块'{board_name}'内多支股票的"
            f"深度分析结果，请进行横向对比。\n\n"
            + past_block
            + "\n".join(stock_summaries)
            + f"\n\n任务：\n"
            "1. 生成一个 Markdown 横向对比表，至少包含以下维度：\n"
            "   估值水平、成长性、动量/技术面、基本面质量、风险因素\n"
            "2. 按推荐优先级排序（#1 最推荐），说明 #1 为什么胜过 #2\n"
            "3. 给出板块配置建议：当前应超配/标配/低配，建议仓位比例\n\n"
            "请用具体证据支持你的判断。"
            + get_language_instruction()
        )

        result = llm.invoke(prompt)
        return {"comparison_report": result.content}

    return comparison_analyst_node
