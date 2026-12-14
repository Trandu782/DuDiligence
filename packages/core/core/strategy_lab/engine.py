"""Multi-strategy composition and execution engine for Strategy Lab.

Orchestrates 1 to 6 composable strategies alongside automatic Benchmark Lump Sum
and Benchmark Monthly DCA baselines on aligned trading dates, enforcing a strict
compute time budget (default ``15.0`` seconds) and zero look-ahead bias.
"""

from __future__ import annotations

import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from core.market_rules import DEFAULT_MARKET_RULES, MarketRules
from core.settings import UserSettings
from core.strategy_lab import allocations as _allocations  # noqa: F401
from core.strategy_lab import funding as _funding  # noqa: F401
from core.strategy_lab.cash_flows import simulate_cash_flow_strategy
from core.strategy_lab.interfaces import (
    DEFAULT_TIME_BUDGET_SECONDS,
    DEFAULT_TRADING_DAYS,
    AllocationContext,
    CashYieldMode,
    FundamentalSnapshot,
    LotMode,
    Matrix,
    StrategyLabError,
    StrategyLabResult,
    StrategySeries,
    Vector,
    allocation_strategies,
    build_allocation_strategy,
    build_funding_schedule,
    fundamental_available_date,
)
from core.strategy_lab.overlays import (
    RebalanceTrigger,
    RebalanceTriggerParams,
    TrendFilterCashOverlay,
    TrendFilterCashParams,
)

MAX_STRATEGIES = 6
MAX_SYMBOLS = 30
_CASH_EPS = 1e-9

SURVIVORSHIP_BIAS_WARNING = (
    "Survivorship-bias notice: universe constituents and liquidity/history filters are "
    "evaluated on the current/selected snapshot; delisted or dropped historical tickers "
    "may be excluded, potentially overstating historical returns."
)

ADJUSTED_PRICE_WARNING = (
    "Adjusted-price & board-lot notice: simulations use split/dividend-adjusted closing "
    "prices (adj_close). Under board_lot_100 mode, lot counts derived from historical "
    "adjusted prices are approximations of historical unadjusted cash prices; T+2 "
    "settlement, daily price limits, and intraday slippage are not modeled in Beta."
)

NON_ADVICE_WARNING = (
    "Decision support only: historical simulation does not guarantee future returns "
    "and is not investment advice."
)

MANDATORY_WARNINGS: tuple[str, ...] = (
    SURVIVORSHIP_BIAS_WARNING,
    ADJUSTED_PRICE_WARNING,
    NON_ADVICE_WARNING,
)


class ComponentSpec(BaseModel):
    """Identifier plus optional parameter dict for a registered Strategy Lab axis."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, description="Registered component identifier.")
    params: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional parameter dictionary validated by the component schema.",
    )


class StrategySpec(BaseModel):
    """Composable strategy specification: Funding x Allocation + Overlay + Rebalance."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, description="Unique identifier for this strategy slot.")
    label: str = Field(min_length=1, description="Human-readable label for this strategy.")
    funding: ComponentSpec = Field(
        default_factory=lambda: ComponentSpec(id="lump_sum"),
        description="Axis 1 funding schedule specification.",
    )
    allocation: ComponentSpec = Field(
        default_factory=lambda: ComponentSpec(id="equal_weight"),
        description="Axis 2 allocation/signal strategy specification.",
    )
    trend_filter: TrendFilterCashParams = Field(
        default_factory=TrendFilterCashParams,
        description="Optional causal SMA trend-filter cash overlay.",
    )
    rebalance_trigger: RebalanceTriggerParams = Field(
        default_factory=RebalanceTriggerParams,
        description="Rebalance trigger configuration (none, calendar, or threshold_band).",
    )


def _compute_daily_returns(prices: Matrix) -> Matrix:
    """Compute aligned daily simple returns matrix ``(T, N)`` with row 0 as ``NaN``."""
    n_days, n_assets = prices.shape
    returns = np.full((n_days, n_assets), np.nan, dtype=np.float64)
    if n_days < 2:
        return returns
    prev = prices[:-1]
    curr = prices[1:]
    valid = np.isfinite(prev) & np.isfinite(curr) & (prev > 0.0) & (curr > 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        returns[1:] = np.where(valid, (curr / prev) - 1.0, np.nan)
    return returns


def _dedupe_warnings(messages: Sequence[str]) -> tuple[str, ...]:
    """Deduplicate non-empty warning strings while preserving insertion order."""
    seen: set[str] = set()
    ordered: list[str] = []
    for msg in messages:
        clean = msg.strip()
        if clean and clean not in seen:
            seen.add(clean)
            ordered.append(clean)
    return tuple(ordered)


def allocation_requires_fundamentals(allocation_id: str) -> bool:
    """Return ``True`` if the registered allocation strategy consumes fundamental snapshots."""
    try:
        strategy_cls = allocation_strategies.get(allocation_id)
    except KeyError:
        return False
    return bool(getattr(strategy_cls, "requires_fundamentals", False))


def _filter_causal_fundamentals(
    fundamental_snapshots: Mapping[str, tuple[FundamentalSnapshot, ...]] | None,
    as_of: date,
) -> Mapping[str, tuple[FundamentalSnapshot, ...]] | None:
    """Slice fundamental snapshots strictly to rows visible on or before ``as_of``."""
    if fundamental_snapshots is None:
        return None
    return {
        sym: tuple(
            snap for snap in snaps if fundamental_available_date(snap) <= as_of
        )
        for sym, snaps in fundamental_snapshots.items()
    }


def _build_rebalance_diagnostic_note(
    *,
    spec: StrategySpec,
    dates: tuple[date, ...],
    lot_mode: LotMode,
    contribute_only: bool,
    sell_count: int,
    scheduled_rebalance_days: int,
) -> str | None:
    """Return a plain-English note explaining zero-sell or short-window rebalance outcomes."""
    mode = spec.rebalance_trigger.mode
    if contribute_only and mode != "none":
        return (
            f"Contribute-to-Underweight DCA never sells existing shares, so the {mode} rebalance "
            "trigger does not execute active sells."
        )

    if mode == "calendar" and scheduled_rebalance_days == 0:
        return (
            f"No post-inception {spec.rebalance_trigger.frequency} rebalance occurred in this "
            f"window ({dates[0].isoformat()} to {dates[-1].isoformat()}), so results match "
            "buy-only deployment."
        )

    if mode in ("calendar", "threshold_band") and sell_count == 0:
        detail = (
            f"calendar {spec.rebalance_trigger.frequency}"
            if mode == "calendar"
            else f"threshold band +/-{round(spec.rebalance_trigger.drift_band * 100.0, 2):g}%"
        )
        if spec.funding.id != "lump_sum" and lot_mode == "board_lot_100":
            return (
                f"Rebalance ({detail}) executed 0 active sells: new DCA cash deposits and "
                "100-share board-lot rounding absorbed all weight drift, so changing rebalance "
                "frequency produces the same result as buy-only investing."
            )
        if spec.funding.id != "lump_sum" and lot_mode == "fractional":
            return (
                f"Rebalance ({detail}) executed 0 active sells: new DCA cash deposits were large "
                "enough to bring underweight holdings back to target without selling existing "
                "shares, so results match buy-only investing."
            )
        if spec.funding.id == "lump_sum" and lot_mode == "board_lot_100":
            return (
                f"Rebalance ({detail}) executed 0 active sells: weight drift never exceeded 1 full "
                "100-share board lot, so no shares were sold."
            )
        return (
            f"Rebalance ({detail}) executed 0 active sells during this period, so results match "
            "buy-only investing."
        )

    return None


def _run_single_strategy(
    *,
    spec: StrategySpec,
    dates: tuple[date, ...],
    symbols: tuple[str, ...],
    prices: Matrix,
    returns: Matrix,
    total_budget_vnd: float,
    user_settings: UserSettings,
    lot_mode: LotMode,
    cash_yield_mode: CashYieldMode,
    benchmark_prices: Vector | None,
    sectors: Mapping[str, str] | None,
    exchanges: Mapping[str, str] | None,
    fundamental_snapshots: Mapping[str, tuple[FundamentalSnapshot, ...]] | None,
    market_rules: MarketRules,
    lot_size: int | None,
    trading_days: int,
    check_time_budget: Any,
) -> StrategySeries:
    """Instantiate and simulate one composed :class:`StrategySpec`."""
    try:
        funding_schedule = build_funding_schedule(spec.funding.id, spec.funding.params)
    except KeyError as exc:
        raise StrategyLabError(f"Unknown funding schedule: {spec.funding.id!r}.") from exc

    try:
        allocation_strategy = build_allocation_strategy(
            spec.allocation.id, spec.allocation.params
        )
    except KeyError as exc:
        raise StrategyLabError(
            f"Unknown allocation strategy: {spec.allocation.id!r}."
        ) from exc

    trend_overlay = TrendFilterCashOverlay(spec.trend_filter)
    rebalance_trigger = RebalanceTrigger(spec.rebalance_trigger)
    rebalance_trigger.prepare(dates)

    n_assets = len(symbols)
    strategy_warnings: list[str] = []
    prev_risk_on_mask: tuple[bool, ...] | None = None
    last_effective_targets: Vector | None = None
    last_targets_risk_on_mask: tuple[bool, ...] | None = None

    def _compute_filtered_targets(
        day_index: int, current_date: date, current_weights: Vector
    ) -> Vector:
        # Strict causality: slice histories strictly up to t - 1 (rows 0 .. day_index - 1).
        prices_hist = prices[:day_index]
        returns_hist = returns[:day_index]
        bench_hist = benchmark_prices[:day_index] if benchmark_prices is not None else None

        alloc_ctx = AllocationContext(
            day_index=day_index,
            current_date=current_date,
            symbols=symbols,
            prices_history=prices_hist,
            returns_history=returns_hist,
            current_weights=current_weights,
            user_settings=user_settings,
            sectors=sectors,
            benchmark_history=bench_hist,
            fundamental_snapshots=_filter_causal_fundamentals(
                fundamental_snapshots, current_date
            ),
        )
        raw_targets = allocation_strategy.target_weights(alloc_ctx)
        alloc_warn = getattr(allocation_strategy, "last_warning", None)
        if isinstance(alloc_warn, str) and alloc_warn:
            strategy_warnings.append(alloc_warn)

        filtered, overlay_warn = trend_overlay.apply(
            raw_targets,
            prices_history=prices_hist,
            benchmark_history=bench_hist,
        )
        if overlay_warn:
            strategy_warnings.append(overlay_warn)
        return filtered

    def _refresh_targets(
        day_index: int,
        current_date: date,
        current_weights: Vector,
        mask: tuple[bool, ...],
    ) -> Vector:
        nonlocal last_effective_targets, last_targets_risk_on_mask
        targets = _compute_filtered_targets(day_index, current_date, current_weights)
        last_effective_targets = targets.copy()
        last_targets_risk_on_mask = mask
        return targets

    def _trade_resolver(
        day_index: int,
        current_date: date,
        current_weights: Vector,
        deployed_value: float,
        actual_cf: float,
        funding_contribute_only: bool,
    ) -> tuple[bool, Vector | None, bool]:
        nonlocal prev_risk_on_mask

        prices_hist = prices[:day_index]
        bench_hist = benchmark_prices[:day_index] if benchmark_prices is not None else None

        mask, mask_warn = trend_overlay.risk_on_mask(
            n_assets=n_assets,
            prices_history=prices_hist,
            benchmark_history=bench_hist,
        )
        if mask_warn:
            strategy_warnings.append(mask_warn)

        regime_flipped = (
            trend_overlay.enabled
            and prev_risk_on_mask is not None
            and mask != prev_risk_on_mask
            and deployed_value > _CASH_EPS
        )
        prev_risk_on_mask = mask

        has_inflow = actual_cf > _CASH_EPS
        is_calendar = rebalance_trigger.is_calendar_day(day_index)

        # Precedence:
        # 1. Trend-filter regime flip (always allowed to sell/re-enter).
        # 2. Scheduled calendar rebalance (respects funding_contribute_only, e.g.
        #    contribute_underweight_dca never sells to rebalance).
        # 3. Threshold-band drift breach (respects funding_contribute_only; skipped
        #    on non-inflow days when active selling is disabled).
        # 4. Non-rebalance funding inflow (always contribute_only=True across all
        #    trigger modes so inflows deploy without active selling).

        # Case 1: Trend-filter regime flip (always allowed to sell/re-enter).
        if regime_flipped:
            targets = _refresh_targets(day_index, current_date, current_weights, mask)
            return True, targets, False

        # Case 2: Scheduled calendar rebalance day (or calendar day with inflow).
        if is_calendar and (deployed_value > _CASH_EPS or has_inflow):
            targets = _refresh_targets(day_index, current_date, current_weights, mask)
            return True, targets, funding_contribute_only

        # Case 3: Threshold-band drift check on existing deployed portfolio.
        if (
            rebalance_trigger.mode == "threshold_band"
            and deployed_value > _CASH_EPS
            and last_effective_targets is not None
            and (not funding_contribute_only or has_inflow)
        ):
            breached, _ = rebalance_trigger.evaluate_threshold_band(
                symbols=symbols,
                current_weights=current_weights,
                target_weights=last_effective_targets,
                total_value=deployed_value,
            )
            if breached:
                fresh_targets = _refresh_targets(day_index, current_date, current_weights, mask)
                _, effective_targets = rebalance_trigger.evaluate_threshold_band(
                    symbols=symbols,
                    current_weights=current_weights,
                    target_weights=fresh_targets,
                    total_value=deployed_value,
                )
                return True, effective_targets, funding_contribute_only

        # Case 4: Funding inflow day (no regime flip, calendar rebalance, or band breach).
        # Inflows always deploy without active selling (contribute_only=True) across
        # all trigger modes ("none", "calendar", "threshold_band"). Under scheduled or
        # band triggers, reuse last_effective_targets once initialized (and aligned
        # with the active trend-filter mask) so non-rebalance inflows do not chase new
        # dynamic signals or silently reset the threshold_band drift reference.
        if has_inflow:
            if (
                last_effective_targets is not None
                and rebalance_trigger.mode in ("calendar", "threshold_band")
                and (not trend_overlay.enabled or mask == last_targets_risk_on_mask)
            ):
                targets = last_effective_targets
            else:
                targets = _refresh_targets(day_index, current_date, current_weights, mask)
            return True, targets, True

        return False, None, funding_contribute_only

    dummy_targets = np.full(n_assets, 1.0 / float(n_assets), dtype=np.float64)
    series = simulate_cash_flow_strategy(
        series_id=spec.id,
        label=spec.label,
        dates=dates,
        symbols=symbols,
        prices=prices,
        total_budget_vnd=total_budget_vnd,
        funding_schedule=funding_schedule,
        target_weights=dummy_targets,
        user_settings=user_settings,
        lot_mode=lot_mode,
        cash_yield_mode=cash_yield_mode,
        benchmark_prices=benchmark_prices,
        market_rules=market_rules,
        exchanges=exchanges,
        lot_size=lot_size,
        trading_days=trading_days,
        trade_resolver=_trade_resolver,
        check_time_budget=check_time_budget,
    )
    scheduled_rebalance_days = (
        sum(1 for i in range(1, len(dates)) if rebalance_trigger.is_calendar_day(i))
        if rebalance_trigger.mode == "calendar"
        else 0
    )
    rebal_note = _build_rebalance_diagnostic_note(
        spec=spec,
        dates=dates,
        lot_mode=lot_mode,
        contribute_only=funding_schedule.contribute_only,
        sell_count=series.sell_count,
        scheduled_rebalance_days=scheduled_rebalance_days,
    )
    if rebal_note is not None:
        strategy_warnings.append(rebal_note)

    deduped = _dedupe_warnings(strategy_warnings)
    return replace(
        series,
        scheduled_rebalance_days=scheduled_rebalance_days,
        warnings=deduped,
    )


def _simulate_benchmark_baselines(
    *,
    dates: tuple[date, ...],
    benchmark_prices: Vector,
    benchmark_label: str,
    total_budget_vnd: float,
    user_settings: UserSettings,
    cash_yield_mode: CashYieldMode,
    trading_days: int,
    check_time_budget: Any,
) -> tuple[StrategySeries, StrategySeries]:
    """Simulate frictionless Benchmark Lump Sum and Benchmark Monthly DCA baselines."""
    bench_matrix = benchmark_prices.reshape(-1, 1)
    bench_symbol = (benchmark_label.strip().upper() or "VNINDEX",)
    bench_settings = UserSettings(
        brokerage_fee_rate=Decimal("0"),
        risk_free_rate=user_settings.risk_free_rate,
    )
    zero_tax_rules = replace(DEFAULT_MARKET_RULES, sell_tax=Decimal("0"))
    unit_weight = np.array([1.0], dtype=np.float64)

    lump_sum = simulate_cash_flow_strategy(
        series_id="benchmark_lump_sum",
        label=f"{benchmark_label} (Lump Sum)",
        dates=dates,
        symbols=bench_symbol,
        prices=bench_matrix,
        total_budget_vnd=total_budget_vnd,
        funding_schedule=build_funding_schedule("lump_sum", None),
        target_weights=unit_weight,
        user_settings=bench_settings,
        lot_mode="fractional",
        cash_yield_mode=cash_yield_mode,
        benchmark_prices=benchmark_prices,
        market_rules=zero_tax_rules,
        trading_days=trading_days,
        check_time_budget=check_time_budget,
    )
    monthly_dca = simulate_cash_flow_strategy(
        series_id="benchmark_monthly_dca",
        label=f"{benchmark_label} (Monthly DCA)",
        dates=dates,
        symbols=bench_symbol,
        prices=bench_matrix,
        total_budget_vnd=total_budget_vnd,
        funding_schedule=build_funding_schedule("fixed_dca", {"frequency": "monthly"}),
        target_weights=unit_weight,
        user_settings=bench_settings,
        lot_mode="fractional",
        cash_yield_mode=cash_yield_mode,
        benchmark_prices=benchmark_prices,
        market_rules=zero_tax_rules,
        trading_days=trading_days,
        check_time_budget=check_time_budget,
    )
    return lump_sum, monthly_dca


def run_strategy_lab(
    *,
    dates: Sequence[date],
    symbols: Sequence[str],
    prices: Matrix,
    strategies: Sequence[StrategySpec],
    total_budget_vnd: float,
    user_settings: UserSettings,
    lot_mode: LotMode = "fractional",
    cash_yield_mode: CashYieldMode = "zero",
    benchmark_prices: Vector | None = None,
    benchmark_label: str = "VNINDEX",
    sectors: Mapping[str, str] | None = None,
    exchanges: Mapping[str, str] | None = None,
    fundamental_snapshots: Mapping[str, Sequence[FundamentalSnapshot]] | None = None,
    market_rules: MarketRules = DEFAULT_MARKET_RULES,
    lot_size: int | None = None,
    trading_days: int = DEFAULT_TRADING_DAYS,
    time_budget_seconds: float = DEFAULT_TIME_BUDGET_SECONDS,
) -> StrategyLabResult:
    """Run 1 to 6 composed strategies plus automatic benchmark baselines.

    Args:
        dates: Sorted trading dates of length ``T`` (``>= 2``).
        symbols: Ticker symbols of length ``N`` (``1 .. 30``).
        prices: Daily ``adj_close`` price levels of shape ``(T, N)``.
        strategies: Between 1 and 6 :class:`StrategySpec` definitions.
        total_budget_vnd: Total VND budget shared identically across every strategy.
        user_settings: Brokerage fee rate and risk-free rate.
        lot_mode: ``"fractional"`` or ``"board_lot_100"``.
        cash_yield_mode: ``"zero"`` or ``"risk_free"``.
        benchmark_prices: Optional aligned benchmark price vector of shape ``(T,)``.
        benchmark_label: Display label for benchmark baselines (default ``"VNINDEX"``).
        sectors: Optional ``{symbol: sector}`` map for sector-constrained strategies.
        exchanges: Optional ``{symbol: exchange}`` map for board-lot sizing.
        market_rules: Vietnamese exchange market rules (sell tax and lot sizes).
        lot_size: Optional explicit lot size override.
        trading_days: Trading days per year for annualization (default ``252``).
        time_budget_seconds: Compute time budget in seconds (default ``15.0``).

    Returns:
        :class:`StrategyLabResult` with aligned daily curves, metrics, optional
        Benchmark Lump Sum & Monthly DCA baselines, mandatory Section 4.5
        disclaimers, and any fallback warnings.
    """
    started = time.monotonic()

    if not math.isfinite(time_budget_seconds) or time_budget_seconds <= 0.0:
        raise StrategyLabError(
            f"time_budget_seconds must be a positive finite number; got {time_budget_seconds}."
        )

    def _check_time_budget() -> None:
        elapsed = time.monotonic() - started
        if elapsed > time_budget_seconds:
            raise StrategyLabError(
                f"Strategy Lab exceeded compute time budget ({time_budget_seconds:.1f}s)."
            )

    clean_dates = tuple(dates)
    clean_symbols = tuple(s.strip().upper() for s in symbols)
    if len(clean_dates) < 2:
        raise StrategyLabError("Provide at least two trading dates to run Strategy Lab.")
    if not clean_symbols:
        raise StrategyLabError("Provide at least one symbol to run Strategy Lab.")
    if len(clean_symbols) > MAX_SYMBOLS:
        raise StrategyLabError(
            f"Strategy Lab supports at most {MAX_SYMBOLS} symbols; got {len(clean_symbols)}."
        )
    if not strategies or len(strategies) > MAX_STRATEGIES:
        raise StrategyLabError(
            f"Provide between 1 and {MAX_STRATEGIES} strategies; got {len(strategies)}."
        )

    seen_ids: set[str] = set()
    for spec in strategies:
        if spec.id in seen_ids:
            raise StrategyLabError(f"Duplicate strategy id: {spec.id!r}.")
        seen_ids.add(spec.id)

    if not math.isfinite(total_budget_vnd) or total_budget_vnd <= 0.0:
        raise StrategyLabError(
            f"total_budget_vnd must be a positive finite number; got {total_budget_vnd}."
        )

    price_matrix = np.asarray(prices, dtype=np.float64)
    if price_matrix.ndim != 2 or price_matrix.shape != (len(clean_dates), len(clean_symbols)):
        raise StrategyLabError(
            f"prices shape must be ({len(clean_dates)}, {len(clean_symbols)}); "
            f"got {price_matrix.shape}."
        )

    bench_arr: Vector | None = None
    if benchmark_prices is not None:
        bench_arr = np.asarray(benchmark_prices, dtype=np.float64)
        if bench_arr.ndim != 1 or bench_arr.shape[0] != len(clean_dates):
            raise StrategyLabError(
                f"benchmark_prices shape must be ({len(clean_dates)},); got {bench_arr.shape}."
            )

    normalized_sectors = (
        {k.strip().upper(): v for k, v in sectors.items()} if sectors is not None else None
    )
    normalized_exchanges = (
        {k.strip().upper(): v for k, v in exchanges.items()} if exchanges is not None else None
    )
    normalized_fundamentals = (
        {k.strip().upper(): tuple(v) for k, v in fundamental_snapshots.items()}
        if fundamental_snapshots is not None
        else None
    )

    returns_matrix = _compute_daily_returns(price_matrix)

    results: list[StrategySeries] = []
    all_warnings: list[str] = list(MANDATORY_WARNINGS)

    for spec in strategies:
        _check_time_budget()
        series = _run_single_strategy(
            spec=spec,
            dates=clean_dates,
            symbols=clean_symbols,
            prices=price_matrix,
            returns=returns_matrix,
            total_budget_vnd=float(total_budget_vnd),
            user_settings=user_settings,
            lot_mode=lot_mode,
            cash_yield_mode=cash_yield_mode,
            benchmark_prices=bench_arr,
            sectors=normalized_sectors,
            exchanges=normalized_exchanges,
            fundamental_snapshots=normalized_fundamentals,
            market_rules=market_rules,
            lot_size=lot_size,
            trading_days=trading_days,
            check_time_budget=_check_time_budget,
        )
        results.append(series)
        all_warnings.extend(series.warnings)

    benchmark_lump_sum: StrategySeries | None = None
    benchmark_monthly_dca: StrategySeries | None = None
    if bench_arr is not None:
        _check_time_budget()
        benchmark_lump_sum, benchmark_monthly_dca = _simulate_benchmark_baselines(
            dates=clean_dates,
            benchmark_prices=bench_arr,
            benchmark_label=benchmark_label,
            total_budget_vnd=float(total_budget_vnd),
            user_settings=user_settings,
            cash_yield_mode=cash_yield_mode,
            trading_days=trading_days,
            check_time_budget=_check_time_budget,
        )

    return StrategyLabResult(
        dates=clean_dates,
        symbols=clean_symbols,
        total_budget_vnd=float(total_budget_vnd),
        lot_mode=lot_mode,
        cash_yield_mode=cash_yield_mode,
        strategies=tuple(results),
        benchmark=benchmark_lump_sum,
        benchmark_dca=benchmark_monthly_dca,
        warnings=_dedupe_warnings(all_warnings),
        trading_days=trading_days,
    )


__all__ = [
    "ADJUSTED_PRICE_WARNING",
    "MANDATORY_WARNINGS",
    "MAX_STRATEGIES",
    "MAX_SYMBOLS",
    "NON_ADVICE_WARNING",
    "SURVIVORSHIP_BIAS_WARNING",
    "ComponentSpec",
    "StrategySpec",
    "allocation_requires_fundamentals",
    "run_strategy_lab",
]
