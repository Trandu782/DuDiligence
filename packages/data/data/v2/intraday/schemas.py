"""Immutable Pydantic v2 schemas for the isolated real-time intraday engine.

All prices and traded values are normalized to VND; all share volumes are
normalized to shares (never 10-share or 100-share lots).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SessionPhase = Literal[
    "PRE_OPEN",
    "ATO",
    "CONTINUOUS_AM",
    "LUNCH_BREAK",
    "CONTINUOUS_PM",
    "ATC",
    "CLOSED",
]


class RawIntradayQuote(BaseModel):
    """Normalized provider-level quote before universe metadata and delta reduction."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    ref_price: float = 0.0
    ceiling_price: float = 0.0
    floor_price: float = 0.0
    last_price: float = 0.0
    expected_price: float = 0.0
    matched_volume: int = 0
    total_volume: int = 0
    total_value: float = 0.0
    high_price: float = 0.0
    low_price: float = 0.0
    avg_price: float = 0.0
    foreign_buy_vol: int = 0
    foreign_sell_vol: int = 0
    bid_levels: tuple[tuple[float, int], ...] = ()
    ask_levels: tuple[tuple[float, int], ...] = ()


class IntradayQuote(BaseModel):
    """Enriched, immutable intraday quote for one ticker in the 499-ticker universe."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    exchange: str
    sector: str | None = None
    company_name: str | None = None
    market_cap: float | None = None
    is_vn30: bool = False
    ref_price: float
    ceiling_price: float
    floor_price: float
    last_price: float
    effective_price: float
    change: float
    change_pct: float
    matched_volume: int
    total_volume: int
    total_value: float
    high_price: float
    low_price: float
    avg_price: float
    foreign_buy_vol: int
    foreign_sell_vol: int
    foreign_net_vol: int
    bid_levels: tuple[tuple[float, int], ...] = ()
    ask_levels: tuple[tuple[float, int], ...] = ()
    is_provisional: bool
    updated_at: datetime


class MinuteBar(BaseModel):
    """Current-session 1-minute OHLCV bar for a single ticker."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    minute_ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int
    is_provisional: bool


class BreadthBlock(BaseModel):
    """Market breadth counts across the active intraday universe."""

    model_config = ConfigDict(frozen=True)

    advancers: int = 0
    decliners: int = 0
    unchanged: int = 0
    ceiling_hits: int = 0
    floor_hits: int = 0
    total_tickers: int = 0


class LiquidityBlock(BaseModel):
    """Aggregate session volume (shares) and traded value (VND)."""

    model_config = ConfigDict(frozen=True)

    total_volume: int = 0
    total_value: float = 0.0


class ForeignFlowBlock(BaseModel):
    """Aggregate foreign investor volume (shares) and estimated net value (VND)."""

    model_config = ConfigDict(frozen=True)

    buy_volume: int = 0
    sell_volume: int = 0
    net_volume: int = 0
    estimated_net_value: float = 0.0


class SectorSummaryItem(BaseModel):
    """Per-sector intraday summary computed once per poll."""

    model_config = ConfigDict(frozen=True)

    sector: str
    ticker_count: int
    advancers: int
    decliners: int
    unchanged: int
    avg_change_pct: float
    total_volume: int
    total_value: float


class ExchangeAnalyticsBlock(BaseModel):
    """Per-exchange intraday breadth, liquidity, and foreign flow rollup."""

    model_config = ConfigDict(frozen=True)

    breadth: BreadthBlock = Field(default_factory=BreadthBlock)
    liquidity: LiquidityBlock = Field(default_factory=LiquidityBlock)
    foreign_flow: ForeignFlowBlock = Field(default_factory=ForeignFlowBlock)


class IntradayAnalyticsBlocks(BaseModel):
    """Pre-aggregated intraday analytics attached to every snapshot."""

    model_config = ConfigDict(frozen=True)

    breadth: BreadthBlock = Field(default_factory=BreadthBlock)
    liquidity: LiquidityBlock = Field(default_factory=LiquidityBlock)
    foreign_flow: ForeignFlowBlock = Field(default_factory=ForeignFlowBlock)
    sector_summary: list[SectorSummaryItem] = Field(default_factory=list)
    by_exchange: dict[str, ExchangeAnalyticsBlock] = Field(default_factory=dict)


class RawIntradayIndexQuote(BaseModel):
    """Normalized provider-level market index quote before snapshot enrichment."""

    model_config = ConfigDict(frozen=True)

    code: str
    value: float = 0.0
    ref_value: float = 0.0
    change: float = 0.0
    change_pct: float = 0.0
    high: float = 0.0
    low: float = 0.0
    total_volume: int = 0
    total_value: float = 0.0
    advancers: int = 0
    decliners: int = 0
    unchanged: int = 0


class IntradayIndexQuote(BaseModel):
    """Enriched, immutable intraday quote for a canonical Vietnam benchmark index."""

    model_config = ConfigDict(frozen=True)

    code: str
    name: str
    exchange: str
    value: float
    ref_value: float
    change: float
    change_pct: float
    high: float
    low: float
    total_volume: int
    total_value: float
    advancers: int
    decliners: int
    unchanged: int
    is_provisional: bool
    updated_at: datetime


class IntradaySnapshot(BaseModel):
    """Immutable point-in-time snapshot of the intraday board and analytics."""

    model_config = ConfigDict(frozen=True)

    as_of: datetime | None = None
    session_phase: SessionPhase = "CLOSED"
    provider_used: str | None = None
    is_provisional: bool = False
    quotes: dict[str, IntradayQuote] = Field(default_factory=dict)
    indices: list[IntradayIndexQuote] = Field(default_factory=list)
    blocks: IntradayAnalyticsBlocks = Field(default_factory=IntradayAnalyticsBlocks)
    stale_seconds: float = 0.0
    error_count: int = 0


__all__ = [
    "BreadthBlock",
    "ExchangeAnalyticsBlock",
    "ForeignFlowBlock",
    "IntradayAnalyticsBlocks",
    "IntradayIndexQuote",
    "IntradayQuote",
    "IntradaySnapshot",
    "LiquidityBlock",
    "MinuteBar",
    "RawIntradayIndexQuote",
    "RawIntradayQuote",
    "SectorSummaryItem",
    "SessionPhase",
]
