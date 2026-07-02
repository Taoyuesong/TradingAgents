"""Pydantic request/response models for the web backend."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class SingleStockRequest(BaseModel):
    ticker: str
    trade_date: str
    asset_type: str = "stock"
    selected_analysts: list[str] = ["market", "social", "news", "fundamentals"]
    # Optional provider/model overrides (keys are read server-side, never here)
    llm_provider: str | None = None
    deep_think_llm: str | None = None
    quick_think_llm: str | None = None
    max_debate_rounds: int | None = None
    max_risk_discuss_rounds: int | None = None
    output_language: str | None = None


class SectorScanRequest(BaseModel):
    board: str
    trade_date: str
    region: str = "CN"
    classification: str = "industry"
    top_n: int = 5
    run_deep: bool = True


class RunStarted(BaseModel):
    run_id: str
    kind: str  # "single" | "sector"
    ws_url: str


class ProviderOption(BaseModel):
    key: str
    label: str


class ModelOption(BaseModel):
    label: str
    value: str


class HistoryRun(BaseModel):
    kind: str  # "single" | "sector"
    name: str  # ticker or board
    trade_date: str
    region: str | None = None
    classification: str | None = None
    signal: str | None = None  # rating for single-stock
    allocation: str | None = None  # for sector
    state_path: str
    report_dir: str | None = None


class MemoryEntryOut(BaseModel):
    date: str
    ticker: str
    rating: str
    pending: bool
    raw: str | None = None
    alpha: str | None = None
    holding: str | None = None
    decision: str = ""
    reflection: str = ""
