"""Shared LangGraph stream → event extraction.

Both the CLI (``cli/main.py``) and the web backend (``web/backend``) consume
the same LangGraph chunk stream from ``graph.graph.stream(..., stream_mode="values")``.
This module is the single source of truth for turning a chunk (a full
``AgentState`` snapshot) into a sequence of typed ``StreamEvent`` objects.

Design split
------------
``iter_events(chunk, ctx)`` performs the *data* mutations needed for
cross-chunk decisions (message dedup, agent-status transitions, report-
section accumulation) directly on ``ctx``, and yields ``StreamEvent``\\ s
that project each mutation.  A consumer then does its own *display* side
effects:

- CLI: ``MessageBuffer.apply(event)`` triggers Rich rendering + disk writes.
- Web: the WebSocket sender just ``send_json(event.model_dump())``.

``ctx`` is duck-typed: the CLI passes its ``MessageBuffer`` (which has
``processed_message_ids``, ``agent_status``, ``report_sections``,
``selected_analysts``); the web backend constructs a plain ``EventContext``.

Behavior note: this is a faithful, behavior-preserving extraction of the
logic that previously lived inline in ``cli/main.py``'s ``run_analysis``
stream loop.  Debate histories (``bull_history`` etc.) are emitted in their
full accumulated form — delta-diffing for flicker-free display is a
frontend concern, not a backend one.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Any, Iterator

from pydantic import BaseModel


# ── Event schema (discriminated by ``type``) ────────────────────────────────


class StreamEvent(BaseModel):
    """Base type for all stream events. Subclasses set their own ``type``."""

    type: str


class AgentStatusEvent(StreamEvent):
    type: str = "agent_status"
    agent: str
    status: str  # "pending" | "in_progress" | "completed"


class MessageEvent(StreamEvent):
    type: str = "message"
    role: str  # "User" | "Agent" | "Data" | "Control" | "System"
    content: str


class ToolCallEvent(StreamEvent):
    type: str = "tool_call"
    name: str
    args: dict[str, Any]


class ReportSectionEvent(StreamEvent):
    type: str = "report_section"
    section: str
    content: str


class StatsEvent(StreamEvent):
    type: str = "stats"
    llm_calls: int
    tool_calls: int
    tokens_in: int
    tokens_out: int


class FinalEvent(StreamEvent):
    type: str = "final"
    signal: str
    final_state: dict[str, Any]


class ErrorEvent(StreamEvent):
    type: str = "error"
    message: str
    recoverable: bool = True


# ── Context ──────────────────────────────────────────────────────────────────


@dataclass
class EventContext:
    """Mutable cross-chunk state shared between ``iter_events`` and consumers.

    The CLI's ``MessageBuffer`` satisfies this interface via duck typing
    (it has the same attributes), so it can be passed directly as ``ctx``.
    """

    selected_analysts: list[str] = field(default_factory=list)
    agent_status: dict[str, str] = field(default_factory=dict)
    report_sections: dict[str, str | None] = field(default_factory=dict)
    processed_message_ids: set = field(default_factory=set)


def _set_agent_status(ctx, agent: str, status: str) -> AgentStatusEvent | None:
    """Set ``agent``→``status`` on ``ctx.agent_status`` if the agent is
    tracked and the status is new.  Returns an event on change, else None.

    Mirrors ``MessageBuffer.update_agent_status``'s ``if agent in
    self.agent_status`` guard, but dedups so consumers (especially the
    WebSocket stream) aren't flooded with no-op transitions.
    """
    if agent not in ctx.agent_status:
        return None
    if ctx.agent_status[agent] == status:
        return None
    ctx.agent_status[agent] = status
    return AgentStatusEvent(agent=agent, status=status)


# ── Ordered analyst metadata (mirrors cli/main.py) ──────────────────────────

ANALYST_ORDER = ["market", "social", "news", "fundamentals"]
ANALYST_AGENT_NAMES = {
    "market": "Market Analyst",
    "social": "Sentiment Analyst",
    "news": "News Analyst",
    "fundamentals": "Fundamentals Analyst",
}
ANALYST_REPORT_MAP = {
    "market": "market_report",
    "social": "sentiment_report",
    "news": "news_report",
    "fundamentals": "fundamentals_report",
}


# ── Message classification (moved verbatim from cli/main.py) ────────────────


def extract_content_string(content):
    """Extract string content from various message formats.
    Returns None if no meaningful text content is found.
    """
    def is_empty(val):
        """Check if value is empty using Python's truthiness."""
        if val is None or val == '':
            return True
        if isinstance(val, str):
            s = val.strip()
            if not s:
                return True
            try:
                return not bool(ast.literal_eval(s))
            except (ValueError, SyntaxError):
                return False  # Can't parse = real text
        return not bool(val)

    if is_empty(content):
        return None

    if isinstance(content, str):
        return content.strip()

    if isinstance(content, dict):
        text = content.get('text', '')
        return text.strip() if not is_empty(text) else None

    if isinstance(content, list):
        text_parts = [
            item.get('text', '').strip() if isinstance(item, dict) and item.get('type') == 'text'
            else (item.strip() if isinstance(item, str) else '')
            for item in content
        ]
        result = ' '.join(t for t in text_parts if t and not is_empty(t))
        return result if result else None

    return str(content).strip() if not is_empty(content) else None


def classify_message_type(message) -> tuple[str, str | None]:
    """Classify a LangChain message into a display role + extracted content.

    Returns ``(role, content)`` where role is one of
    ``User | Agent | Data | Control | System`` and content is a string or
    ``None``.
    """
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    content = extract_content_string(getattr(message, 'content', None))

    if isinstance(message, HumanMessage):
        if content and content.strip() == "Continue":
            return ("Control", content)
        return ("User", content)

    if isinstance(message, ToolMessage):
        return ("Data", content)

    if isinstance(message, AIMessage):
        return ("Agent", content)

    return ("System", content)


# ── Chunk → events ───────────────────────────────────────────────────────────


def iter_events(chunk: dict, ctx) -> Iterator[StreamEvent]:
    """Yield ``StreamEvent``\\ s for one LangGraph chunk, mutating ``ctx``.

    Faithful extraction of ``cli/main.py``'s stream-consumption loop:
    message/tool-call extraction with id-based dedup, analyst status
    transitions, research-debate / trader / risk-debate section routing.
    """
    # ── Messages + tool calls (dedup by message.id) ─────────────────────
    for message in chunk.get("messages", []):
        msg_id = getattr(message, "id", None)
        if msg_id is not None:
            if msg_id in ctx.processed_message_ids:
                continue
            ctx.processed_message_ids.add(msg_id)

        role, content = classify_message_type(message)
        if content and content.strip():
            yield MessageEvent(role=role, content=content)

        if hasattr(message, "tool_calls") and message.tool_calls:
            for tool_call in message.tool_calls:
                if isinstance(tool_call, dict):
                    name = tool_call["name"]
                    args = tool_call["args"]
                else:
                    name = tool_call.name
                    args = tool_call.args
                if not isinstance(args, dict):
                    args = {"value": args}
                yield ToolCallEvent(name=name, args=args)

    # ── Analyst status transitions ──────────────────────────────────────
    # Mirrors update_analyst_statuses(): write the section (for has_report
    # checks below), then derive status from accumulated report_sections.
    selected = ctx.selected_analysts
    found_active = False
    for analyst_key in ANALYST_ORDER:
        if analyst_key not in selected:
            continue
        agent_name = ANALYST_AGENT_NAMES[analyst_key]
        report_key = ANALYST_REPORT_MAP[analyst_key]

        if chunk.get(report_key):
            ctx.report_sections[report_key] = chunk[report_key]
            yield ReportSectionEvent(section=report_key, content=chunk[report_key])

        has_report = bool(ctx.report_sections.get(report_key))
        if has_report:
            ev = _set_agent_status(ctx, agent_name, "completed")
            if ev:
                yield ev
        elif not found_active:
            ev = _set_agent_status(ctx, agent_name, "in_progress")
            if ev:
                yield ev
            found_active = True
        else:
            ev = _set_agent_status(ctx, agent_name, "pending")
            if ev:
                yield ev

    # All analysts done → research team kicks off
    if (
        not found_active
        and selected
        and ctx.agent_status.get("Bull Researcher") == "pending"
    ):
        ev = _set_agent_status(ctx, "Bull Researcher", "in_progress")
        if ev:
            yield ev

    # ── Research Team (investment debate) ───────────────────────────────
    if chunk.get("investment_debate_state"):
        debate_state = chunk["investment_debate_state"]
        bull_hist = debate_state.get("bull_history", "").strip()
        bear_hist = debate_state.get("bear_history", "").strip()
        judge = debate_state.get("judge_decision", "").strip()

        if bull_hist or bear_hist:
            # Research team → in_progress (Bull, Bear, Research Manager)
            for agent in ("Bull Researcher", "Bear Researcher", "Research Manager"):
                ev = _set_agent_status(ctx, agent, "in_progress")
                if ev:
                    yield ev
        if bull_hist:
            content = f"### Bull Researcher Analysis\n{bull_hist}"
            ctx.report_sections["investment_plan"] = content
            yield ReportSectionEvent(section="investment_plan", content=content)
        if bear_hist:
            content = f"### Bear Researcher Analysis\n{bear_hist}"
            ctx.report_sections["investment_plan"] = content
            yield ReportSectionEvent(section="investment_plan", content=content)
        if judge:
            content = f"### Research Manager Decision\n{judge}"
            ctx.report_sections["investment_plan"] = content
            yield ReportSectionEvent(section="investment_plan", content=content)
            for agent in ("Bull Researcher", "Bear Researcher", "Research Manager"):
                _set_agent_status(ctx, agent, "completed")
            ev = _set_agent_status(ctx, "Trader", "in_progress")
            if ev:
                yield ev

    # ── Trading Team ────────────────────────────────────────────────────
    if chunk.get("trader_investment_plan"):
        plan = chunk["trader_investment_plan"]
        ctx.report_sections["trader_investment_plan"] = plan
        yield ReportSectionEvent(section="trader_investment_plan", content=plan)
        if ctx.agent_status.get("Trader") != "completed":
            _set_agent_status(ctx, "Trader", "completed")
            ev = _set_agent_status(ctx, "Aggressive Analyst", "in_progress")
            if ev:
                yield ev

    # ── Risk Management Team (risk debate) ──────────────────────────────
    if chunk.get("risk_debate_state"):
        risk_state = chunk["risk_debate_state"]
        agg_hist = risk_state.get("aggressive_history", "").strip()
        con_hist = risk_state.get("conservative_history", "").strip()
        neu_hist = risk_state.get("neutral_history", "").strip()
        judge = risk_state.get("judge_decision", "").strip()

        if agg_hist:
            if ctx.agent_status.get("Aggressive Analyst") != "completed":
                ev = _set_agent_status(ctx, "Aggressive Analyst", "in_progress")
                if ev:
                    yield ev
            content = f"### Aggressive Analyst Analysis\n{agg_hist}"
            ctx.report_sections["final_trade_decision"] = content
            yield ReportSectionEvent(section="final_trade_decision", content=content)
        if con_hist:
            if ctx.agent_status.get("Conservative Analyst") != "completed":
                ev = _set_agent_status(ctx, "Conservative Analyst", "in_progress")
                if ev:
                    yield ev
            content = f"### Conservative Analyst Analysis\n{con_hist}"
            ctx.report_sections["final_trade_decision"] = content
            yield ReportSectionEvent(section="final_trade_decision", content=content)
        if neu_hist:
            if ctx.agent_status.get("Neutral Analyst") != "completed":
                ev = _set_agent_status(ctx, "Neutral Analyst", "in_progress")
                if ev:
                    yield ev
            content = f"### Neutral Analyst Analysis\n{neu_hist}"
            ctx.report_sections["final_trade_decision"] = content
            yield ReportSectionEvent(section="final_trade_decision", content=content)
        if judge and ctx.agent_status.get("Portfolio Manager") != "completed":
            _set_agent_status(ctx, "Portfolio Manager", "in_progress")
            content = f"### Portfolio Manager Decision\n{judge}"
            ctx.report_sections["final_trade_decision"] = content
            yield ReportSectionEvent(section="final_trade_decision", content=content)
            for agent in (
                "Aggressive Analyst",
                "Conservative Analyst",
                "Neutral Analyst",
                "Portfolio Manager",
            ):
                _set_agent_status(ctx, agent, "completed")
