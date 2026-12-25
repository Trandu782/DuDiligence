"""Pydantic request and response schemas for /api/v1/backtest."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.api.v1.schemas import Assumptions
from core.optimize import DEFAULT_MAX_WEIGHT
from core.settings import UserSettings
from core.validation import FiniteFloat, MarketDate, TickerSymbol


class BacktestMethodOption(BaseModel):
    """Registry metadata for one backtest method."""

    id: str
    name: str
    description: str
    parameter_schema: dict[str, Any] | None


class BacktestDefaults(BaseModel):
    """Conservative defaults preselected by the UI."""

    method_id: str
    train_ratio: float
    window_type: Literal["rolling", "expanding"]
    lookback_days: int
    rebalance_days: int
    num_paths: int
    expected_block_length: int
    horizon_days: int
    benchmark: str
    max_weight: float


class BacktestOptionsResponse(BaseModel):
    """Available backtest methods, defaults, and universe scope."""

    methods: list[BacktestMethodOption]
    defaults: BacktestDefaults
    beta_universe: str = Field(
        default="all",
        description="Universe scope for backtesting (all HOSE/HNX/UPCoM symbols).",
    )
    max_stocks: int


class PrecomputedReturnsPayload(BaseModel):
    """Optional client-supplied aligned returns matrix (avoids v2_daily_prices egress)."""

    dates: list[date] = Field(..., min_length=2, max_length=2500)
    columns: list[TickerSymbol] = Field(..., min_length=1, max_length=30)
    data: list[list[FiniteFloat | None]] = Field(..., min_length=2, max_length=2500)

    @model_validator(mode="after")
    def _validate_matrix(self) -> PrecomputedReturnsPayload:
        if len(self.data) != len(self.dates):
            raise ValueError("precomputed_returns.data row count must match dates length.")
        n_cols = len(self.columns)
        for idx, row in enumerate(self.data):
            if len(row) != n_cols:
                raise ValueError(
                    f"precomputed_returns.data row {idx} length ({len(row)}) "
                    f"must match columns length ({n_cols})."
                )
        return self


class BacktestRequest(BaseModel):
    """Request payload for running an out-of-sample backtest or block bootstrap."""

    symbols: list[TickerSymbol] = Field(..., min_length=1, max_length=30)
    start: MarketDate
    end: MarketDate
    method_id: Literal["chronological_split", "walk_forward", "block_bootstrap"] = (
        "chronological_split"
    )
    params: dict[str, Any] = Field(default_factory=dict)
    max_weight: float = Field(default=DEFAULT_MAX_WEIGHT, gt=0.0, le=1.0)
    max_sector_weight: float | None = Field(default=None, gt=0.0, le=1.0)
    sectors: dict[TickerSymbol, str] | None = None
    benchmark: str = Field(
        default="VNINDEX",
        description="Benchmark index code (VNINDEX, VN30, UPCOMINDEX; HNXINDEX archived, data through 2026-12-23).",
    )
    settings: UserSettings | None = None
    precomputed_returns: PrecomputedReturnsPayload | None = None
    target_weights: dict[TickerSymbol, FiniteFloat] | None = None
    portfolio_label: str | None = Field(default=None, max_length=60)


class BacktestMetricsResponse(BaseModel):
    """Performance and cost summary metrics for one backtest series."""

    cagr: float
    annualized_volatility: float
    sharpe: float
    max_drawdown: float
    annual_turnover: float
    total_cost_drag: float
    in_sample_sharpe: float | None = None
    in_sample_cagr: float | None = None


class WeightSnapshotResponse(BaseModel):
    """Target portfolio weights applied on one rebalance date."""

    date: str
    weights: dict[str, float]


class BacktestSeriesResponse(BaseModel):
    """Gross and net equity/drawdown curves and summary metrics for one strategy."""

    id: str
    label: str
    dates: list[str]
    gross_growth: list[float]
    net_growth: list[float]
    gross_drawdown: list[float]
    net_drawdown: list[float]
    gross_metrics: BacktestMetricsResponse
    net_metrics: BacktestMetricsResponse
    weight_snapshots: list[WeightSnapshotResponse] = Field(default_factory=list)
    average_weights: dict[str, float] = Field(default_factory=dict)


class BacktestResponse(BaseModel):
    """Out-of-sample backtest response (chronological split or walk-forward)."""

    kind: Literal["backtest"] = "backtest"
    method_id: str
    method_name: str
    oos_start: str
    oos_end: str
    dates: list[str]
    strategies: list[BacktestSeriesResponse]
    baselines: list[BacktestSeriesResponse]
    warnings: list[str]
    rebalance_dates: list[str]
    assumptions: Assumptions
    used_precomputed_returns: bool


class BootstrapBandSeriesResponse(BaseModel):
    """Percentile growth-of-100 bands for the selected portfolio vs equal-weight median."""

    days: list[int]
    p5: list[float]
    p25: list[float]
    p50: list[float]
    p75: list[float]
    p95: list[float]
    equal_weight_p50: list[float]


class BootstrapStatSummaryResponse(BaseModel):
    """5th, 50th, and 95th percentile summary for one distribution metric."""

    p5: float
    p50: float
    p95: float


class BootstrapResponse(BaseModel):
    """Stationary block bootstrap resampling response."""

    kind: Literal["bootstrap"] = "bootstrap"
    method_id: str
    method_name: str
    num_paths: int
    expected_block_length: int
    horizon_days: int
    seed: int | None
    growth_bands: BootstrapBandSeriesResponse
    sharpe: BootstrapStatSummaryResponse
    cagr: BootstrapStatSummaryResponse
    volatility: BootstrapStatSummaryResponse
    max_drawdown: BootstrapStatSummaryResponse
    win_rate_vs_equal_weight: float
    warnings: list[str]
    assumptions: Assumptions
    used_precomputed_returns: bool
    symbols: list[str] = Field(default_factory=list)
    target_weights: dict[str, float] = Field(default_factory=dict)
    equal_weights: dict[str, float] = Field(default_factory=dict)
    portfolio_label: str = "Selected Mix"
