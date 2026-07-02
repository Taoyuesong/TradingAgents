# TradingAgents/graph/conditional_logic.py

from langgraph.graph import END

from tradingagents.agents.utils.agent_states import AgentState


class ConditionalLogic:
    """Handles conditional logic for determining graph flow."""

    def __init__(self, max_debate_rounds=1, max_risk_discuss_rounds=1,
                 max_sector_tool_rounds=3):
        """Initialize with configuration parameters."""
        self.max_debate_rounds = max_debate_rounds
        self.max_risk_discuss_rounds = max_risk_discuss_rounds
        self.max_sector_tool_rounds = max_sector_tool_rounds

    def should_continue_market(self, state: AgentState):
        """Determine if market analysis should continue."""
        messages = state["messages"]
        last_message = messages[-1]
        if last_message.tool_calls:
            return "tools_market"
        return "Msg Clear Market"

    def should_continue_social(self, state: AgentState):
        """Determine if sentiment-analyst tool round should continue.

        Method name keeps the legacy ``social`` suffix to match the
        ``AnalystType.SOCIAL = "social"`` wire value (saved-config
        back-compat); the returned ``clear_node`` label uses the v0.2.5
        rename so it matches the node registered by the execution plan.
        """
        messages = state["messages"]
        last_message = messages[-1]
        if last_message.tool_calls:
            return "tools_social"
        return "Msg Clear Sentiment"

    def should_continue_news(self, state: AgentState):
        """Determine if news analysis should continue."""
        messages = state["messages"]
        last_message = messages[-1]
        if last_message.tool_calls:
            return "tools_news"
        return "Msg Clear News"

    def should_continue_fundamentals(self, state: AgentState):
        """Determine if fundamentals analysis should continue."""
        messages = state["messages"]
        last_message = messages[-1]
        if last_message.tool_calls:
            return "tools_fundamentals"
        return "Msg Clear Fundamentals"

    def should_continue_debate(self, state: AgentState) -> str:
        """Determine if debate should continue."""

        if (
            state["investment_debate_state"]["count"] >= 2 * self.max_debate_rounds
        ):  # 3 rounds of back-and-forth between 2 agents
            return "Research Manager"
        if state["investment_debate_state"]["current_response"].startswith("Bull"):
            return "Bear Researcher"
        return "Bull Researcher"

    def should_continue_risk_analysis(self, state: AgentState) -> str:
        """Determine if risk analysis should continue."""
        if (
            state["risk_debate_state"]["count"] >= 3 * self.max_risk_discuss_rounds
        ):  # 3 rounds of back-and-forth between 3 agents
            return "Portfolio Manager"
        if state["risk_debate_state"]["latest_speaker"].startswith("Aggressive"):
            return "Conservative Analyst"
        if state["risk_debate_state"]["latest_speaker"].startswith("Conservative"):
            return "Neutral Analyst"
        return "Aggressive Analyst"

    # ── Sector scanning conditional edges ──────────────────────────────
    # These accept *any* MessagesState subclass (both AgentState and
    # SectorScanState have ``messages``), so they are typed loosely.

    def should_continue_sector(self, state):
        """Sector Overview agent: continue tool loop or move to Screening?

        Capped at *max_tool_rounds* (default 3) so a persistent data-source
        outage (e.g. CDN blocking) doesn't create an infinite retry loop.
        When the cap is hit the agent is forced to proceed with whatever
        context it has gathered so far.
        """
        messages = state["messages"]
        last_message = messages[-1]

        if not last_message.tool_calls:
            return "Msg Clear Sector"

        # Count how many AI→Tool→AI rounds we've already done.
        # Each round produces one AIMessage with tool_calls + one ToolMessage.
        max_rounds = getattr(self, "max_sector_tool_rounds", 3)
        tool_rounds = 0
        for msg in messages:
            if hasattr(msg, "tool_calls") and msg.tool_calls:
                tool_rounds += 1

        if tool_rounds >= max_rounds:
            # Force the agent to stop retrying and write a report from
            # whatever partial data it has (or an error report if nothing
            # was fetched).
            return "Msg Clear Sector"

        return "tools_sector_overview"

    def should_continue_screening(self, state):
        """Screening agent: continue tool loop or end the graph?

        ``MsgClear`` resets the message list via ``RemoveMessage``, so
        the per-phase cap applies independently — we simply count all
        AIMessage-with-tool_calls in the current state.
        """
        messages = state["messages"]
        last_message = messages[-1]

        if not last_message.tool_calls:
            return END

        max_rounds = getattr(self, "max_sector_tool_rounds", 3)
        tool_rounds = 0
        for msg in messages:
            if hasattr(msg, "tool_calls") and msg.tool_calls:
                tool_rounds += 1

        if tool_rounds >= max_rounds:
            return END

        return "tools_sector_screening"
