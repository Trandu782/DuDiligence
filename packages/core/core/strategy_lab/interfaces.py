"""Interfaces, registries, and immutable result types for Strategy Lab.

Strategy Lab composes two pluggable axes following the repository's
``Interface + Registry[T]`` pattern:

* :class:`FundingSchedule` -> :data:`funding_schedules`
* :class:`AllocationStrategy` -> :data:`allocation_strategies`

This package is pure domain logic (stdlib, NumPy, SciPy, Pydantic, and pure
``core.*`` modules only) with zero web, database, or network dependencies.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Literal, Protocol, cast

import numpy as np
from numpy.typing import NDArray

from core.registry import Registry
from core.settings import UserSettings

type Matrix = NDArray[np.float64]
type Vector = NDArray[np.float64]
type LotMode = Literal["fractional", "board_lot_100"]
type CashYieldMode = Literal["zero", "risk_free"]
type OrderSide = Literal["buy", "sell"]

DEFAULT_TRADING_DAYS = 252
DEFAULT_LOT_SIZE = 100
DEFAULT_TIME_BUDGET_SECONDS = 15.0
MIN_ELIGIBLE_OBSERVATIONS = 60
FUNDAMENTAL_LAG_QUARTER_DAYS = 45
FUNDAMENTAL_LAG_ANNUAL_DAYS = 90


class StrategyLabError(ValueError):
    """Raised when a Strategy Lab simulation cannot run due to invalid inputs."""


@dataclass(frozen=True)
class CashFlowEvent:
    """One external transfer between reserve cash and the deployed portfolio.

    Positive ``amount_vnd`` represents a transfer into the deployed portfolio
    from ``reserve_cash``. Negative ``amount_vnd`` represents a withdrawal from
    the deployed portfolio back to ``reserve_cash``.
    """

    date: date
    amount_vnd: float
    kind: str = "deposit"
    note: str = ""


@dataclass(frozen=True)
class TradeEvent:
    """One executed buy or sell order recorded by the portfolio ledger."""

    date: date
    symbol: str
    side: OrderSide
    shares: float
    price: float
    notional_vnd: float
    fee_vnd: float
    tax_vnd: float

    @property
    def total_cost_vnd(self) -> float:
        """Return the total transaction cost (brokerage fee plus sell tax) in VND."""
        return self.fee_vnd + self.tax_vnd


@dataclass(frozen=True)
class WeightSnapshot:
    """Target portfolio weights applied on one allocation or rebalance date."""

    date: date
    weights: Mapping[str, float]


@dataclass(frozen=True)
class StrategyLabMetrics:
    """Summary performance, risk, turnover, and cost metrics for one strategy.

    Field names follow ``docs/strategy-lab/BETA_PLAN.md`` Section 4.4 so the
    engine, API schemas, and UI glossary share one canonical contract.
    """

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
    total_fees_vnd: float = 0.0
    total_tax_vnd: float = 0.0
    ending_residual_cash_vnd: float = 0.0


@dataclass(frozen=True)
class StrategySeries:
    """Aligned daily VND curves, TWR series, drawdown, and metrics for one strategy.

    Two-bucket wealth conservation holds on every day ``t``:
    ``total_value_vnd[t] == invested_equity_vnd[t] + residual_cash_vnd[t] + reserve_cash_vnd[t]``
    and ``cash_vnd[t] == residual_cash_vnd[t] + reserve_cash_vnd[t]``.
    """

    id: str
    label: str
    dates: tuple[date, ...]
    total_value_vnd: tuple[float, ...]
    invested_equity_vnd: tuple[float, ...]
    cash_vnd: tuple[float, ...]
    cumulative_contributed_vnd: tuple[float, ...]
    twr_growth_100: tuple[float, ...]
    drawdown: tuple[float, ...]
    metrics: StrategyLabMetrics
    residual_cash_vnd: tuple[float, ...] = ()
    reserve_cash_vnd: tuple[float, ...] = ()
    weight_snapshots: tuple[WeightSnapshot, ...] = ()
    average_weights: Mapping[str, float] = field(default_factory=dict)
    trade_count: int = 0
    sell_count: int = 0
    rebalance_sell_days: int = 0
    scheduled_rebalance_days: int = 0
    cash_flows: tuple[CashFlowEvent, ...] = ()
    trades: tuple[TradeEvent, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class StrategyLabResult:
    """Complete Strategy Lab simulation result across strategies and optional benchmark."""

    dates: tuple[date, ...]
    symbols: tuple[str, ...]
    total_budget_vnd: float
    lot_mode: LotMode
    cash_yield_mode: CashYieldMode
    strategies: tuple[StrategySeries, ...]
    benchmark: StrategySeries | None = None
    benchmark_dca: StrategySeries | None = None
    warnings: tuple[str, ...] = ()
    trading_days: int = DEFAULT_TRADING_DAYS


# -- Funding Schedule Axis ---------------------------------------------------


@dataclass(frozen=True)
class FundingContext:
    """Read-only state passed to a :class:`FundingSchedule` on each trading day."""

    day_index: int
    current_date: date
    dates: tuple[date, ...]
    total_budget: float
    reserve_cash: float
    portfolio_value: float
    portfolio_drawdown: float
    benchmark_drawdown: float | None = None

    @property
    def remaining_budget(self) -> float:
        """Alias for ``reserve_cash`` (undeployed budget available for transfer)."""
        return self.reserve_cash


@dataclass(frozen=True)
class FundingDecision:
    """Cash-flow and execution decision returned for a single trading day."""

    cash_flow_vnd: float = 0.0
    contribute_only: bool = False
    kind: str = "deposit"
    note: str = ""
    trigger_rebalance: bool = False


class FundingSchedule(Protocol):
    """Protocol implemented by every registered funding schedule."""

    id: str
    contribute_only: bool

    def prepare(self, dates: Sequence[date], total_budget: float) -> None:
        """Initialize per-run schedule state for ``dates`` and ``total_budget``."""
        ...

    def decide(self, context: FundingContext) -> FundingDecision:
        """Return the cash-flow decision for ``context.day_index``."""
        ...


# -- Allocation Strategy Axis ------------------------------------------------


@dataclass(frozen=True)
class FundamentalSnapshot:
    """Point-in-time fundamental ratio observation for one ticker and period.

    ``period_end`` is the fiscal period closing date (e.g. ``2024-03-31`` for Q1
    or ``2024-12-31`` for Q4/FY). Visibility is governed by a strict causal
    reporting lag: 45 days after quarter-end for Q1-Q3, and 90 days after
    year-end for Q4/FY (annual).
    """

    symbol: str
    period_end: date
    period_type: Literal["quarter", "annual", "ttm"] = "quarter"
    roe: float | None = None
    pe: float | None = None
    pb: float | None = None
    debt_to_equity: float | None = None
    available_date: date | None = None


def fundamental_reporting_lag_days(period_end: date, period_type: str) -> int:
    """Return strict reporting lag in calendar days (45 for Q1-Q3, 90 for Q4/FY)."""
    if period_type == "annual" or period_end.month == 12:
        return FUNDAMENTAL_LAG_ANNUAL_DAYS
    return FUNDAMENTAL_LAG_QUARTER_DAYS


def fundamental_available_date(snapshot: FundamentalSnapshot) -> date:
    """Return the earliest date ``t`` on which ``snapshot`` may be observed."""
    min_lagged = snapshot.period_end + timedelta(
        days=fundamental_reporting_lag_days(snapshot.period_end, snapshot.period_type)
    )
    if snapshot.available_date is not None and snapshot.available_date > min_lagged:
        return snapshot.available_date
    return min_lagged


def _period_type_priority(period_type: str) -> int:
    """Tie-break priority when two rows share the same ``period_end``."""
    if period_type == "annual":
        return 3
    if period_type == "ttm":
        return 2
    return 1


def resolve_point_in_time_fundamental(
    snapshots: Sequence[FundamentalSnapshot] | None,
    *,
    as_of: date,
) -> FundamentalSnapshot | None:
    """Return the latest strictly causal snapshot with ``available_date <= as_of``."""
    if not snapshots:
        return None
    best: FundamentalSnapshot | None = None
    best_key: tuple[date, int, date] | None = None
    for snap in snapshots:
        avail = fundamental_available_date(snap)
        if avail > as_of:
            continue
        key = (snap.period_end, _period_type_priority(snap.period_type), avail)
        if best_key is None or key > best_key:
            best = snap
            best_key = key
    return best


@dataclass(frozen=True)
class AllocationContext:
    """Read-only history passed to an :class:`AllocationStrategy` on a rebalance day."""

    day_index: int
    current_date: date
    symbols: tuple[str, ...]
    prices_history: Matrix
    returns_history: Matrix
    current_weights: Vector
    user_settings: UserSettings
    sectors: Mapping[str, str] | None = None
    benchmark_history: Vector | None = None
    fundamental_snapshots: Mapping[str, tuple[FundamentalSnapshot, ...]] | None = None


class AllocationStrategy(Protocol):
    """Protocol implemented by every registered allocation/signal strategy."""

    id: str

    def target_weights(self, context: AllocationContext) -> Vector:
        """Return long-only target weights of shape ``(N,)`` summing to ``<= 1``."""
        ...


# -- Registries & Factories --------------------------------------------------

#: Registry of every available funding schedule.
funding_schedules: Registry[FundingSchedule] = Registry()

#: Registry of every available allocation strategy.
allocation_strategies: Registry[AllocationStrategy] = Registry()


class _FundingScheduleFactory(Protocol):
    """Constructor shape shared by every funding schedule."""

    def __call__(self, params: dict[str, Any] | None = None) -> FundingSchedule: ...


class _AllocationStrategyFactory(Protocol):
    """Constructor shape shared by every allocation strategy."""

    def __call__(self, params: dict[str, Any] | None = None) -> AllocationStrategy: ...


def build_funding_schedule(
    identifier: str,
    params: dict[str, Any] | None = None,
    *,
    registry: Registry[FundingSchedule] | None = None,
) -> FundingSchedule:
    """Instantiate the funding schedule registered under ``identifier``.

    Raises:
        KeyError: If ``identifier`` is unknown.
        pydantic.ValidationError: If ``params`` does not match the schedule schema.
    """
    factory = cast("_FundingScheduleFactory", (registry or funding_schedules).get(identifier))
    return factory(params)


def build_allocation_strategy(
    identifier: str,
    params: dict[str, Any] | None = None,
    *,
    registry: Registry[AllocationStrategy] | None = None,
) -> AllocationStrategy:
    """Instantiate the allocation strategy registered under ``identifier``.

    Raises:
        KeyError: If ``identifier`` is unknown.
        pydantic.ValidationError: If ``params`` does not match the strategy schema.
    """
    factory = cast(
        "_AllocationStrategyFactory", (registry or allocation_strategies).get(identifier)
    )
    return factory(params)


__all__ = [
    "DEFAULT_LOT_SIZE",
    "DEFAULT_TIME_BUDGET_SECONDS",
    "DEFAULT_TRADING_DAYS",
    "FUNDAMENTAL_LAG_ANNUAL_DAYS",
    "FUNDAMENTAL_LAG_QUARTER_DAYS",
    "MIN_ELIGIBLE_OBSERVATIONS",
    "AllocationContext",
    "AllocationStrategy",
    "CashFlowEvent",
    "CashYieldMode",
    "FundamentalSnapshot",
    "FundingContext",
    "FundingDecision",
    "FundingSchedule",
    "LotMode",
    "Matrix",
    "OrderSide",
    "StrategyLabError",
    "StrategyLabMetrics",
    "StrategyLabResult",
    "StrategySeries",
    "TradeEvent",
    "Vector",
    "WeightSnapshot",
    "allocation_strategies",
    "build_allocation_strategy",
    "build_funding_schedule",
    "fundamental_available_date",
    "fundamental_reporting_lag_days",
    "funding_schedules",
    "resolve_point_in_time_fundamental",
]
