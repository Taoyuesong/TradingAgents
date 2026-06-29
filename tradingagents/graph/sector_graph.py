"""Sector scanning LangGraph.

Builds a lightweight 3-node graph for Phase 1 + 2 of the sector deep-scan
pipeline.  Phase 3 (per-stock deep analysis) and Phase 4 (cross-comparison)
are orchestrated in Python (``TradingAgentsGraph.sector_scan()``) and reuse
the existing ``propagate()`` multi-agent pipeline plus a direct LLM call.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from tradingagents.agents.analysts.sector_analyst import (
    create_screening_analyst,
    create_sector_analyst,
)
from tradingagents.agents.utils.agent_states import SectorScanState
from tradingagents.agents.utils.agent_utils import create_msg_delete


class SectorGraphSetup:
    """Builds the sector scanning LangGraph (Phase 1-2 only).

    Deliberately small — no debate loops, no risk management — because
    sector scanning is about breadth rather than adversarial depth.
    """

    def __init__(
        self,
        quick_thinking_llm: Any,
        deep_thinking_llm: Any,
        tool_node: ToolNode,
        conditional_logic: Any,
    ):
        self.quick_thinking_llm = quick_thinking_llm
        self.deep_thinking_llm = deep_thinking_llm
        self.tool_node = tool_node
        self.conditional_logic = conditional_logic

    def setup_graph(self):
        """Set up and return a compiled LangGraph workflow (no checkpointer).

        Graph structure::

            START
              │
              ▼
            Sector Overview ◄── tools_sector_overview
              │ (no tool_calls)
              ▼
            Msg Clear Sector
              │
              ▼
            Screening Agent ◄── tools_sector_screening
              │ (no tool_calls)
              ▼
             END

        Two separate tool nodes wrapping the same tool set ensure
        tool-results always return to the correct agent — a single
        shared tool-node with ``tools_sector → Sector Overview`` would
        send screening-phase tool calls back to the wrong agent.
        """
        workflow = StateGraph(SectorScanState)

        # ── Nodes ──────────────────────────────────────────────────────
        from langgraph.prebuilt import ToolNode as TN

        overview_tools = TN(self.tool_node.tools_by_name.values())
        screening_tools = TN(self.tool_node.tools_by_name.values())

        workflow.add_node(
            "Sector Overview",
            create_sector_analyst(self.quick_thinking_llm),
        )
        workflow.add_node("tools_sector_overview", overview_tools)
        workflow.add_node("Msg Clear Sector", create_msg_delete())
        workflow.add_node(
            "Screening Agent",
            create_screening_analyst(self.quick_thinking_llm),
        )
        workflow.add_node("tools_sector_screening", screening_tools)

        # ── Edges ──────────────────────────────────────────────────────
        workflow.add_edge(START, "Sector Overview")

        # Tool loop: Sector Overview ↔ tools_sector_overview
        workflow.add_conditional_edges(
            "Sector Overview",
            self.conditional_logic.should_continue_sector,
            {
                "tools_sector_overview": "tools_sector_overview",
                "Msg Clear Sector": "Msg Clear Sector",
            },
        )
        workflow.add_edge("tools_sector_overview", "Sector Overview")

        # Screening phase with its own dedicated tool loop
        workflow.add_edge("Msg Clear Sector", "Screening Agent")
        workflow.add_conditional_edges(
            "Screening Agent",
            self.conditional_logic.should_continue_screening,
            {
                "tools_sector_screening": "tools_sector_screening",
                END: END,
            },
        )
        workflow.add_edge("tools_sector_screening", "Screening Agent")

        return workflow
