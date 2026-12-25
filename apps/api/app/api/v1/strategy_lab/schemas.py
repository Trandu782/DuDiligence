"""Pydantic request and response schemas for /api/v1/strategy-lab."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.api.v1.schemas import Assumptions
from core.optimize import DEFAULT_MAX_WEIGHT
from core.settings import UserSettings
from core.strategy_lab import (
    MAX_STRATEGIES,
    CashYieldMode,
    ComponentSpec,
    LotMode,
    RebalanceTriggerParams,
    TrendFilterCashParams,
)
from core.validation import FiniteFloat, MarketDate, TickerSymbol


class StrategyLabComponentOption(BaseModel):
    """Registry metadata for one funding schedule or allocation strategy."""

    id: str
    name: str
    description: str
    parameter_schema: dict[str, Any] | None


class StrategyLabDefaults(BaseModel):
    """Conservative defaults preselected by the Strategy Lab UI."""

    total_budget_vnd: float
    lot_mode: LotMode
    cash_yield_mode: CashYieldMode
    max_weight: float
    benchmark: str


class StrategyLabOptionsResponse(BaseModel):
    """Available Strategy Lab funding schedules, allocations, overlays, and limits."""

    funding_schedules: list[StrategyLabComponentOption]
    allocation_strategies: list[StrategyLabComponentOption]
    trend_filter_scopes: list[Literal["benchmark", "per_stock"]]
    rebalance_triggers: list[Literal["none", "calendar", "threshold_band"]]
    benchmarks: list[str] = Field(
        ...,
        description="Supported benchmark index codes (VNINDEX, VN30, UPCOMINDEX; HNXINDEX archived, data through 2026-12-23).",
    )
    lot_modes: list[LotMode]
    cash_yield_modes: list[CashYieldMode]
    max_stocks: int
    max_strategies: int = MAX_STRATEGIES
    defaults: StrategyLabDefaults


class StrategySpecRequest(BaseModel):
    """One composable strategy slot: Funding x Allocation + Overlay + Rebalance."""

    id: str = Field(..., min_length=1, max_length=60)
    label: str = Field(..., min_length=1, max_length=80)
    funding: ComponentSpec = Field(default_factory=lambda: ComponentSpec(id="lump_sum"))
    allocation: ComponentSpec = Field(
        default_factory=lambda: ComponentSpec(id="equal_weight")
    )
    trend_filter: TrendFilterCashParams = Field(default_factory=TrendFilterCashParams)
    rebalance_trigger: RebalanceTriggerParams = Field(
        default_factory=RebalanceTriggerParams
    )


class StrategyLabRunRequest(BaseModel):
    """Request payload for running a Strategy Lab multi-strategy comparison."""

    symbols: list[TickerSymbol] = Field(..., min_length=1, max_length=30)
    start: MarketDate
    end: MarketDate
    total_budget_vnd: FiniteFloat = Field(default=100_000_000.0, gt=0.0)
    lot_mode: LotMode = "board_lot_100"
    cash_yield_mode: CashYieldMode = "zero"
    max_weight: float = Field(default=DEFAULT_MAX_WEIGHT, gt=0.0, le=1.0)
    max_sector_weight: float | None = Field(default=None, gt=0.0, le=1.0)
    benchmark: str = Field(
        default="VNINDEX",
        description="Benchmark index code (VNINDEX, VN30, UPCOMINDEX; HNXINDEX archived, data through 2026-12-23).",
    )
    strategies: list[StrategySpecRequest] = Field(
        ..., min_length=1, max_length=MAX_STRATEGIES
    )
    sectors: dict[TickerSymbol, str] | None = None
    settings: UserSettings | None = None


class CashFlowEventResponse(BaseModel):
    """One external transfer between reserve cash and the deployed portfolio."""

    date: str
    amount_vnd: float
    kind: str
    note: str = ""


class WeightSnapshotResponse(BaseModel):
    """Target portfolio weights applied on one allocation or rebalance date."""

    date: str
    weights: dict[str, float]


class StrategyLabMetricsResponse(BaseModel):
    """Summary performance, risk, turnover, and cost metrics for one strategy."""

    total_budget_vnd: float
    total_invested_vnd: float
    ending_reserve_cash_vnd: float
    final_value_vnd: float
    net_profit_vnd: float
    net_profit_pct: float
    xirr: float | None
    twr: float
    annualized_volatility: float
    sharpe: float | None
    max_drawdown: float
    annual_turnover: float
    total_fees_and_tax_vnd: float
    cost_drag_pct: float
    total_fees_vnd: float
    total_tax_vnd: float
    ending_residual_cash_vnd: float


class StrategyLabSeriesResponse(BaseModel):
    """Aligned daily VND curves, TWR series, drawdown, and metrics for one strategy."""

    id: str
    label: str
    dates: list[str]
    total_value_vnd: list[float]
    invested_equity_vnd: list[float]
    cash_vnd: list[float]
    cumulative_contributed_vnd: list[float]
    twr_growth_100: list[float]
    drawdown: list[float]
    residual_cash_vnd: list[float]
    reserve_cash_vnd: list[float]
    metrics: StrategyLabMetricsResponse
    cash_flows: list[CashFlowEventResponse] = Field(default_factory=list)
    weight_snapshots: list[WeightSnapshotResponse] = Field(default_factory=list)
    average_weights: dict[str, float] = Field(default_factory=dict)
    trade_count: int = 0
    sell_count: int = 0
    rebalance_sell_days: int = 0
    scheduled_rebalance_days: int = 0
    warnings: list[str] = Field(default_factory=list)


class StrategyLabAssumptions(Assumptions):
    """Echoed user settings plus Vietnamese market rules and data snapshot date."""

    sell_tax: float
    lot_size: int
    data_as_of: str | None = None


class StrategyLabRunResponse(BaseModel):
    """Complete Strategy Lab simulation response."""

    dates: list[str]
    strategies: list[StrategyLabSeriesResponse]
    baselines: list[StrategyLabSeriesResponse]
    warnings: list[str]
    assumptions: StrategyLabAssumptions
    lot_mode: LotMode
    cash_yield_mode: CashYieldMode
    compute_ms: float
