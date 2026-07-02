# TradingAgents/graph/reflection.py

from typing import Any


class Reflector:
    """Handles reflection on trading decisions."""

    def __init__(self, quick_thinking_llm: Any):
        """Initialize the reflector with an LLM."""
        self.quick_thinking_llm = quick_thinking_llm
        self.log_reflection_prompt = self._get_log_reflection_prompt()

    def _get_log_reflection_prompt(self) -> str:
        """Concise prompt for reflect_on_final_decision (Phase B log entries).

        Produces 2-4 sentences of plain prose — compact enough to be re-injected
        into future agent prompts without bloating the context window.
        """
        return (
            "You are a trading analyst reviewing your own past decision now that the outcome is known.\n"
            "Write exactly 2-4 sentences of plain prose (no bullets, no headers, no markdown).\n\n"
            "Cover in order:\n"
            "1. Was the directional call correct? (cite the alpha figure)\n"
            "2. Which part of the investment thesis held or failed?\n"
            "3. One concrete lesson to apply to the next similar analysis.\n\n"
            "Be specific and terse. Your output will be stored verbatim in a decision log "
            "and re-read by future analysts, so every word must earn its place."
        )

    def reflect_on_final_decision(
        self,
        final_decision: str,
        raw_return: float,
        alpha_return: float,
        benchmark_name: str = "SPY",
    ) -> str:
        """Single reflection call on the final trade decision with outcome context.

        Used by Phase B deferred reflection. The final_trade_decision already
        synthesises all analyst insights, so no separate market context is needed.
        ``benchmark_name`` is the label used for the alpha line (e.g. ``"SPY"``
        for US tickers, ``"^N225"`` for ``.T`` listings); defaults to SPY for
        callers that haven't been updated to thread the benchmark through.
        """
        messages = [
            ("system", self.log_reflection_prompt),
            (
                "human",
                (
                    f"Raw return: {raw_return:+.1%}\n"
                    f"Alpha vs {benchmark_name}: {alpha_return:+.1%}\n\n"
                    f"Final Decision:\n{final_decision}"
                ),
            ),
        ]
        return self.quick_thinking_llm.invoke(messages).content

    def _get_sector_reflection_prompt(self) -> str:
        """Prompt for reflecting on a sector-level scan recommendation."""
        return (
            "You are a sector strategist reviewing your past board-level "
            "recommendation now that outcomes are known.\n"
            "Write exactly 3-5 sentences of plain prose (no bullets, no headers, "
            "no markdown).\n\n"
            "Cover in order:\n"
            "1. Was the sector allocation direction correct? (cite the sector index "
            "return vs the benchmark)\n"
            "2. Did the ranked picks beat the sector average? Which ones "
            "outperformed or disappointed?\n"
            "3. One concrete lesson to apply to the next sector scan of this board.\n\n"
            "Be specific and terse. Your output will be stored verbatim in a "
            "decision log and re-read by future sector scans."
        )

    def reflect_on_sector_scan(
        self,
        decision_text: str,
        board_return: float,
        benchmark_return: float | None,
        stock_outcomes: list[dict],
        benchmark_name: str = "SPY",
    ) -> str:
        """Reflect on a past sector scan recommendation.

        Args:
            decision_text: The DECISION block from the sector memory log entry.
            board_return: Sector / board index return over the holding period.
            benchmark_return: Benchmark index return (or None).
            stock_outcomes: List of {ticker, raw, alpha} per shortlisted stock.
            benchmark_name: Label for the benchmark (e.g. "SPY", "000001.SS").
        """
        alpha_str = "n/a"
        if benchmark_return is not None:
            alpha = board_return - benchmark_return
            alpha_str = f"{alpha:+.1%} (vs {benchmark_name})"

        stock_lines = []
        for s in stock_outcomes:
            raw_str = f"{s['raw']:+.1%}" if s.get('raw') is not None else "n/a"
            alpha_s = f"{s.get('alpha', 0):+.1%}" if s.get('alpha') is not None else "n/a"
            stock_lines.append(
                f"  {s['ticker']}: raw={raw_str}, alpha={alpha_s}"
            )

        messages = [
            ("system", self._get_sector_reflection_prompt()),
            (
                "human",
                (
                    f"Sector index return: {board_return:+.1%}\n"
                    f"Alpha: {alpha_str}\n\n"
                    f"Recommended stocks and their returns:\n"
                    + "\n".join(stock_lines)
                    + f"\n\nOriginal Decision:\n{decision_text}"
                ),
            ),
        ]
        return self.quick_thinking_llm.invoke(messages).content
