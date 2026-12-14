"""Integration tests for run_strategy_lab: causality, baselines, overlays, budget."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest

import core.strategy_lab.engine as engine_module
from core.settings import UserSettings
from core.strategy_lab import (
    ADJUSTED_PRICE_WARNING,
    DEFAULT_TIME_BUDGET_SECONDS,
    NON_ADVICE_WARNING,
    SURVIVORSHIP_BIAS_WARNING,
    ComponentSpec,
    RebalanceTriggerParams,
    StrategyLabError,
    StrategySpec,
    TrendFilterCashParams,
    run_strategy_lab,
)
from core.strategy_lab.funding import select_cadence_indices
from core.strategy_lab.overlays import select_rebalance_indices


def _trading_dates(start: date, count: int) -> list[date]:
    out: list[date] = []
    cur = start
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur)
        cur += timedelta(days=1)
    return out


def _synthetic_market(
    n_days: int = 200, seed: int = 123
) -> tuple[list[date], np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    dates = _trading_dates(date(2024, 1, 2), n_days)
    # 3 distinct stocks: steady winner, volatile stock, defensive stock
    r0 = rng.normal(0.0012, 0.012, size=n_days)
    r1 = rng.normal(0.0002, 0.025, size=n_days)
    r2 = rng.normal(0.0005, 0.007, size=n_days)
    returns = np.column_stack([r0, r1, r2])
    prices = np.full((n_days, 3), 25_000.0, dtype=np.float64)
    for t in range(1, n_days):
        prices[t] = prices[t - 1] * (1.0 + returns[t])
    bench_r = 0.4 * r0 + 0.3 * r1 + 0.3 * r2
    bench = np.full(n_days, 1200.0, dtype=np.float64)
    for t in range(1, n_days):
        bench[t] = bench[t - 1] * (1.0 + bench_r[t])
    return dates, prices, bench


def test_run_strategy_lab_baselines_disclaimers_and_all_axes() -> None:
    dates, prices, bench = _synthetic_market(180)
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.03)
    budget = 100_000_000.0

    specs = [
        StrategySpec(
            id="ls_ew",
            label="Lump Sum EW",
            funding=ComponentSpec(id="lump_sum"),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="monthly"),
        ),
        StrategySpec(
            id="dca_mv",
            label="Monthly DCA MinVar",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="min_variance", params={"lookback_days": 90}),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="quarterly"),
        ),
        StrategySpec(
            id="cu_mom",
            label="Contribute-Underweight Momentum",
            funding=ComponentSpec(id="contribute_underweight_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(
                id="momentum_top_k", params={"lookback_days": 80, "skip_days": 10, "top_k": 2}
            ),
            rebalance_trigger=RebalanceTriggerParams(mode="none"),
        ),
        StrategySpec(
            id="ls_iv_band",
            label="Lump Sum InvVol Band",
            funding=ComponentSpec(id="lump_sum"),
            allocation=ComponentSpec(id="inverse_volatility", params={"lookback_days": 90}),
            rebalance_trigger=RebalanceTriggerParams(mode="threshold_band", drift_band=0.05),
        ),
    ]

    result = run_strategy_lab(
        dates=dates,
        symbols=("FPT", "VCB", "HPG"),
        prices=prices,
        strategies=specs,
        total_budget_vnd=budget,
        user_settings=settings,
        lot_mode="board_lot_100",
        cash_yield_mode="risk_free",
        benchmark_prices=bench,
        benchmark_label="VNINDEX",
    )

    assert len(result.strategies) == 4
    assert result.benchmark is not None
    assert result.benchmark.id == "benchmark_lump_sum"
    assert result.benchmark_dca is not None
    assert result.benchmark_dca.id == "benchmark_monthly_dca"
    assert len(result.benchmark.dates) == len(dates)
    assert len(result.benchmark_dca.dates) == len(dates)

    # Mandatory Section 4.5 disclaimers always present.
    assert SURVIVORSHIP_BIAS_WARNING in result.warnings
    assert ADJUSTED_PRICE_WARNING in result.warnings
    assert NON_ADVICE_WARNING in result.warnings
    # Plus fallback warning from early-window (< 60 obs) solves.
    assert len(result.warnings) > 3

    # Total-budget parity on session 0 across all strategies and benchmark baselines.
    for series in (*result.strategies, result.benchmark, result.benchmark_dca):
        assert series.metrics.total_budget_vnd == pytest.approx(budget, rel=1e-12)
        assert len(series.total_value_vnd) == len(dates)


def test_zero_lookahead_bias_end_to_end() -> None:
    dates, prices_orig, bench_orig = _synthetic_market(180, seed=55)
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.03)
    cutoff = 120

    # Mutate all prices and benchmark strictly at t >= cutoff.
    prices_mut = prices_orig.copy()
    prices_mut[cutoff:, 0] *= 3.5
    prices_mut[cutoff:, 1] *= 0.25
    bench_mut = bench_orig.copy()
    bench_mut[cutoff:] *= 0.4

    specs = [
        StrategySpec(
            id="mom_trend",
            label="Momentum + Trend",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(
                id="momentum_top_k",
                params={"lookback_days": 80, "skip_days": 5, "top_k": 2},
            ),
            trend_filter=TrendFilterCashParams(enabled=True, scope="benchmark", sma_window=30),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="monthly"),
        ),
        StrategySpec(
            id="mv_band",
            label="MinVar + Band",
            funding=ComponentSpec(id="lump_sum"),
            allocation=ComponentSpec(id="min_variance", params={"lookback_days": 80}),
            rebalance_trigger=RebalanceTriggerParams(mode="threshold_band", drift_band=0.04),
        ),
        StrategySpec(
            id="lv_perstock",
            label="LowVol + PerStock Trend",
            funding=ComponentSpec(id="lump_sum"),
            allocation=ComponentSpec(
                id="low_volatility_top_k", params={"lookback_days": 80, "top_k": 2}
            ),
            trend_filter=TrendFilterCashParams(
                enabled=True, scope="per_stock", sma_window=30, reallocate_cash=True
            ),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="monthly"),
        ),
    ]

    res_orig = run_strategy_lab(
        dates=dates,
        symbols=("A", "B", "C"),
        prices=prices_orig,
        strategies=specs,
        total_budget_vnd=100_000_000.0,
        user_settings=settings,
        benchmark_prices=bench_orig,
    )
    res_mut = run_strategy_lab(
        dates=dates,
        symbols=("A", "B", "C"),
        prices=prices_mut,
        strategies=specs,
        total_budget_vnd=100_000_000.0,
        user_settings=settings,
        benchmark_prices=bench_mut,
    )

    cutoff_date = dates[cutoff]
    for s_orig, s_mut in zip(res_orig.strategies, res_mut.strategies, strict=True):
        # Every daily curve value strictly before cutoff must be identical.
        assert s_orig.total_value_vnd[:cutoff] == pytest.approx(
            s_mut.total_value_vnd[:cutoff], rel=1e-12, abs=1e-9
        )
        assert s_orig.invested_equity_vnd[:cutoff] == pytest.approx(
            s_mut.invested_equity_vnd[:cutoff], rel=1e-12, abs=1e-9
        )
        assert s_orig.cash_vnd[:cutoff] == pytest.approx(
            s_mut.cash_vnd[:cutoff], rel=1e-12, abs=1e-9
        )
        # Every trade and weight snapshot before cutoff_date must be identical.
        trades_orig = [tr for tr in s_orig.trades if tr.date < cutoff_date]
        trades_mut = [tr for tr in s_mut.trades if tr.date < cutoff_date]
        assert trades_orig == trades_mut
        snaps_orig = [sn for sn in s_orig.weight_snapshots if sn.date < cutoff_date]
        snaps_mut = [sn for sn in s_mut.weight_snapshots if sn.date < cutoff_date]
        assert snaps_orig == snaps_mut


def test_threshold_band_vs_calendar_rebalancing_behavior() -> None:
    # Asset 0 grows +0.5%/day, Asset 1 flat -> weights drift smoothly.
    n_days = 120
    dates = _trading_dates(date(2024, 1, 2), n_days)
    p0 = 20_000.0 * (1.005 ** np.arange(n_days))
    p1 = np.full(n_days, 20_000.0, dtype=np.float64)
    prices = np.column_stack([p0, p1])
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.0)

    specs = [
        StrategySpec(
            id="none",
            label="No Rebalance",
            funding=ComponentSpec(id="lump_sum"),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="none"),
        ),
        StrategySpec(
            id="weekly",
            label="Weekly Calendar",
            funding=ComponentSpec(id="lump_sum"),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="weekly"),
        ),
        StrategySpec(
            id="wide_band",
            label="Threshold Band 10%",
            funding=ComponentSpec(id="lump_sum"),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="threshold_band", drift_band=0.10),
        ),
    ]

    result = run_strategy_lab(
        dates=dates,
        symbols=("GROW", "FLAT"),
        prices=prices,
        strategies=specs,
        total_budget_vnd=100_000_000.0,
        user_settings=settings,
    )
    by_id = {s.id: s for s in result.strategies}
    # No rebalance: only day-0 initial buys (2 trades, 0 sells).
    assert by_id["none"].trade_count == 2
    assert all(tr.side == "buy" for tr in by_id["none"].trades)
    # Weekly calendar trades far more frequently than a wide 10% drift band.
    assert by_id["weekly"].trade_count > by_id["wide_band"].trade_count > by_id["none"].trade_count


def test_trend_filter_cash_exits_and_reenters_in_engine() -> None:
    n_days = 90
    dates = _trading_dates(date(2024, 1, 2), n_days)
    # Benchmark rises for 40 days, crashes below 20-day SMA on days 40..64, recovers 65..89.
    bench = np.concatenate(
        [
            np.linspace(1000.0, 1200.0, 40),
            np.linspace(900.0, 850.0, 25),
            np.linspace(1250.0, 1400.0, 25),
        ]
    )
    prices = np.column_stack([bench * 20.0, bench * 30.0])
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.0)

    spec = StrategySpec(
        id="trend_bench",
        label="Trend Benchmark",
        funding=ComponentSpec(id="lump_sum"),
        allocation=ComponentSpec(id="equal_weight"),
        trend_filter=TrendFilterCashParams(enabled=True, scope="benchmark", sma_window=20),
        rebalance_trigger=RebalanceTriggerParams(mode="none"),
    )
    result = run_strategy_lab(
        dates=dates,
        symbols=("A", "B"),
        prices=prices,
        strategies=[spec],
        total_budget_vnd=100_000_000.0,
        user_settings=settings,
        benchmark_prices=bench,
    )
    series = result.strategies[0]
    # Invested day 0, exited to 0 equity in crash (day 50), re-entered in recovery (day 85).
    assert series.invested_equity_vnd[10] > 50_000_000.0
    assert series.invested_equity_vnd[50] == pytest.approx(0.0, abs=1e-6)
    assert series.residual_cash_vnd[50] > 50_000_000.0
    assert series.invested_equity_vnd[85] > 50_000_000.0


def test_time_budget_enforcement_default_15s(monkeypatch: pytest.MonkeyPatch) -> None:
    assert DEFAULT_TIME_BUDGET_SECONDS == 15.0
    dates, prices, _ = _synthetic_market(80)
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.03)
    spec = StrategySpec(id="ew", label="EW")

    # Simulate monotonic clock jumping past 15.0s after start.
    ticks = iter([100.0, 100.1, 116.0])
    monkeypatch.setattr(engine_module.time, "monotonic", lambda: next(ticks, 120.0))

    with pytest.raises(StrategyLabError, match="time budget"):
        run_strategy_lab(
            dates=dates,
            symbols=("A", "B", "C"),
            prices=prices,
            strategies=[spec],
            total_budget_vnd=100_000_000.0,
            user_settings=settings,
            time_budget_seconds=15.0,
        )


def test_engine_validation_bounds() -> None:
    dates, prices, _ = _synthetic_market(30)
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.03)

    # 0 strategies rejected.
    with pytest.raises(StrategyLabError):
        run_strategy_lab(
            dates=dates,
            symbols=("A", "B", "C"),
            prices=prices,
            strategies=[],
            total_budget_vnd=100_000_000.0,
            user_settings=settings,
        )

    # > 6 strategies rejected.
    too_many = [StrategySpec(id=f"s{i}", label=f"S{i}") for i in range(7)]
    with pytest.raises(StrategyLabError):
        run_strategy_lab(
            dates=dates,
            symbols=("A", "B", "C"),
            prices=prices,
            strategies=too_many,
            total_budget_vnd=100_000_000.0,
            user_settings=settings,
        )

    # Duplicate strategy IDs rejected.
    dupes = [StrategySpec(id="dup", label="One"), StrategySpec(id="dup", label="Two")]
    with pytest.raises(StrategyLabError):
        run_strategy_lab(
            dates=dates,
            symbols=("A", "B", "C"),
            prices=prices,
            strategies=dupes,
            total_budget_vnd=100_000_000.0,
            user_settings=settings,
        )


def test_fixed_dca_calendar_rebalance_frequencies_differ() -> None:
    # Span ~2 full calendar years so annual, quarterly, and monthly cadences diverge clearly.
    n_days = 520
    dates = _trading_dates(date(2024, 1, 2), n_days)
    t_idx = np.arange(n_days, dtype=np.float64)
    # Strongly diverging asset trajectories force persistent weight drift on every period.
    p_grow = 20_000.0 * (1.005 ** t_idx)
    p_flat = np.full(n_days, 20_000.0, dtype=np.float64)
    p_slow = 20_000.0 * (1.0005 ** t_idx)
    prices = np.column_stack([p_grow, p_flat, p_slow])
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.0)

    specs = [
        StrategySpec(
            id="monthly",
            label="DCA + Monthly Rebalance",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="monthly"),
        ),
        StrategySpec(
            id="quarterly",
            label="DCA + Quarterly Rebalance",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="quarterly"),
        ),
        StrategySpec(
            id="annual",
            label="DCA + Annual Rebalance",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="annual"),
        ),
        StrategySpec(
            id="none",
            label="DCA + No Rebalance",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="none"),
        ),
    ]

    result = run_strategy_lab(
        dates=dates,
        symbols=("GROW", "FLAT", "SLOW"),
        prices=prices,
        strategies=specs,
        total_budget_vnd=240_000_000.0,
        user_settings=settings,
    )
    by_id = {s.id: s for s in result.strategies}

    dca_dates = {dates[i] for i in select_cadence_indices(dates, frequency="monthly")}
    rebal_dates_by_freq = {
        freq: {dates[i] for i in select_rebalance_indices(dates, frequency=freq)}
        for freq in ("monthly", "quarterly", "annual")
    }

    sell_counts: dict[str, int] = {}
    for key in ("monthly", "quarterly", "annual", "none"):
        series = by_id[key]
        sells = [tr for tr in series.trades if tr.side == "sell"]
        buys = [tr for tr in series.trades if tr.side == "buy"]
        sell_counts[key] = len(sells)

        if key == "none":
            assert len(sells) == 0
            non_rebal_dca_dates = dca_dates
        else:
            allowed_sell_dates = rebal_dates_by_freq[key]
            assert {tr.date for tr in sells} <= allowed_sell_dates
            non_rebal_dca_dates = dca_dates - allowed_sell_dates

        # Non-rebalance monthly DCA dates must still deploy cash via buy-only trades.
        buy_dates = {tr.date for tr in buys}
        sell_dates = {tr.date for tr in sells}
        assert non_rebal_dca_dates <= buy_dates
        assert non_rebal_dca_dates.isdisjoint(sell_dates)

    assert sell_counts["monthly"] > sell_counts["quarterly"] > sell_counts["annual"] > 0
    assert sell_counts["none"] == 0

    finals = [by_id[k].metrics.final_value_vnd for k in ("monthly", "quarterly", "annual")]
    turnovers = [by_id[k].metrics.annual_turnover for k in ("monthly", "quarterly", "annual")]
    fees_and_tax = [
        by_id[k].metrics.total_fees_and_tax_vnd for k in ("monthly", "quarterly", "annual")
    ]
    assert len({round(v, 4) for v in finals}) == 3
    assert len({round(v, 8) for v in turnovers}) == 3
    assert len({round(v, 4) for v in fees_and_tax}) == 3


def test_fixed_dca_calendar_dynamic_allocation_reuses_targets_and_is_causal() -> None:
    n_days = 520
    dates = _trading_dates(date(2024, 1, 2), n_days)
    t_idx = np.arange(n_days, dtype=np.float64)
    # Rotating sinusoidal trends ensure momentum_top_k rankings flip across quarters/years.
    prices = np.column_stack(
        [
            20_000.0 * np.exp(0.0008 * t_idx + 0.45 * np.sin(t_idx / 45.0)),
            20_000.0 * np.exp(0.0006 * t_idx + 0.45 * np.cos(t_idx / 45.0)),
            20_000.0 * np.exp(0.0004 * t_idx - 0.45 * np.sin(t_idx / 45.0)),
            20_000.0 * np.exp(0.0002 * t_idx - 0.45 * np.cos(t_idx / 45.0)),
        ]
    )
    bench = np.mean(prices, axis=1) / 20.0
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.02)

    specs = [
        StrategySpec(
            id="dca_mom_quarterly",
            label="DCA Momentum Quarterly",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(
                id="momentum_top_k",
                params={"lookback_days": 60, "skip_days": 5, "top_k": 2},
            ),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="quarterly"),
        ),
        StrategySpec(
            id="dca_mom_annual",
            label="DCA Momentum Annual",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(
                id="momentum_top_k",
                params={"lookback_days": 60, "skip_days": 5, "top_k": 2},
            ),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="annual"),
        ),
    ]

    res_orig = run_strategy_lab(
        dates=dates,
        symbols=("A", "B", "C", "D"),
        prices=prices,
        strategies=specs,
        total_budget_vnd=240_000_000.0,
        user_settings=settings,
        benchmark_prices=bench,
    )

    # Non-calendar monthly DCA inflows must reuse the previous calendar targets (no signal chasing)
    # and execute zero sells.
    for series, freq in zip(res_orig.strategies, ("quarterly", "annual"), strict=True):
        rebal_dates = {dates[i] for i in select_rebalance_indices(dates, frequency=freq)}
        assert {tr.date for tr in series.trades if tr.side == "sell"} <= rebal_dates

        last_rebal_weights: dict[str, float] | None = None
        for snap in series.weight_snapshots:
            if snap.date in rebal_dates:
                last_rebal_weights = snap.weights
            else:
                assert last_rebal_weights is not None
                assert snap.weights == pytest.approx(last_rebal_weights, abs=1e-12)

    # Zero look-ahead bias check with future price/benchmark shock at cutoff.
    cutoff = 300
    prices_mut = prices.copy()
    prices_mut[cutoff:, 0] *= 3.0
    prices_mut[cutoff:, 3] *= 0.3
    bench_mut = bench.copy()
    bench_mut[cutoff:] *= 0.5

    res_mut = run_strategy_lab(
        dates=dates,
        symbols=("A", "B", "C", "D"),
        prices=prices_mut,
        strategies=specs,
        total_budget_vnd=240_000_000.0,
        user_settings=settings,
        benchmark_prices=bench_mut,
    )

    cutoff_date = dates[cutoff]
    for s_orig, s_mut in zip(res_orig.strategies, res_mut.strategies, strict=True):
        assert s_orig.total_value_vnd[:cutoff] == pytest.approx(
            s_mut.total_value_vnd[:cutoff], rel=1e-12, abs=1e-9
        )
        assert [tr for tr in s_orig.trades if tr.date < cutoff_date] == [
            tr for tr in s_mut.trades if tr.date < cutoff_date
        ]
        assert [sn for sn in s_orig.weight_snapshots if sn.date < cutoff_date] == [
            sn for sn in s_mut.weight_snapshots if sn.date < cutoff_date
        ]


def test_contribute_underweight_dca_preserves_zero_sells_with_active_triggers() -> None:
    n_days = 260
    dates = _trading_dates(date(2024, 1, 2), n_days)
    t_idx = np.arange(n_days, dtype=np.float64)
    prices = np.column_stack(
        [
            20_000.0 * (1.004 ** t_idx),
            np.full(n_days, 20_000.0, dtype=np.float64),
        ]
    )
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.0)

    specs = [
        StrategySpec(
            id="cu_calendar",
            label="Contribute-Underweight + Monthly Calendar",
            funding=ComponentSpec(id="contribute_underweight_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="monthly"),
        ),
        StrategySpec(
            id="cu_band",
            label="Contribute-Underweight + Threshold Band",
            funding=ComponentSpec(id="contribute_underweight_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="threshold_band", drift_band=0.03),
        ),
    ]

    result = run_strategy_lab(
        dates=dates,
        symbols=("GROW", "FLAT"),
        prices=prices,
        strategies=specs,
        total_budget_vnd=120_000_000.0,
        user_settings=settings,
    )
    for series in result.strategies:
        assert series.trade_count > 0
        assert all(tr.side == "buy" for tr in series.trades)
        assert series.metrics.total_tax_vnd == pytest.approx(0.0, abs=1e-12)


def test_short_window_zero_sell_and_contribute_only_diagnostics() -> None:
    # 6-month window (~130 trading days) with mild drift so DCA inflows + 100-share
    # board lots absorb all drift and execute 0 active sells.
    n_days = 130
    dates = _trading_dates(date(2024, 1, 2), n_days)
    t_idx = np.arange(n_days, dtype=np.float64)
    prices = np.column_stack(
        [
            25_000.0 * (1.0005 ** t_idx),
            25_000.0 * (1.0002 ** t_idx),
            25_000.0 * (1.0000 ** t_idx),
        ]
    )
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.0)

    specs = [
        StrategySpec(
            id="dca_monthly",
            label="DCA Monthly Rebal",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="monthly"),
        ),
        StrategySpec(
            id="dca_quarterly",
            label="DCA Quarterly Rebal",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="quarterly"),
        ),
        StrategySpec(
            id="dca_annual",
            label="DCA Annual Rebal",
            funding=ComponentSpec(id="fixed_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="annual"),
        ),
        StrategySpec(
            id="cu_monthly",
            label="Contribute Underweight + Monthly",
            funding=ComponentSpec(id="contribute_underweight_dca", params={"frequency": "monthly"}),
            allocation=ComponentSpec(id="equal_weight"),
            rebalance_trigger=RebalanceTriggerParams(mode="calendar", frequency="monthly"),
        ),
    ]

    result = run_strategy_lab(
        dates=dates,
        symbols=("FPT", "VNM", "HPG"),
        prices=prices,
        strategies=specs,
        total_budget_vnd=100_000_000.0,
        user_settings=settings,
        lot_mode="board_lot_100",
    )
    by_id = {s.id: s for s in result.strategies}

    # Annual over 6 months has 0 post-inception rebalance dates -> short-window explanation.
    annual = by_id["dca_annual"]
    assert annual.scheduled_rebalance_days == 0
    assert annual.sell_count == 0
    assert annual.rebalance_sell_days == 0
    assert any("No post-inception annual rebalance occurred" in w for w in annual.warnings)

    # Monthly & quarterly have post-inception rebalance dates, 0 active sells, and
    # emit the DCA inflow + board-lot absorption explanation.
    for key in ("dca_monthly", "dca_quarterly"):
        series = by_id[key]
        assert series.scheduled_rebalance_days > 0
        assert series.sell_count == 0
        assert series.rebalance_sell_days == 0
        assert any(
            "executed 0 active sells" in w and "board-lot rounding absorbed" in w
            for w in series.warnings
        )

    # Contribute-to-Underweight DCA with active calendar trigger emits buy-only explanation.
    cu = by_id["cu_monthly"]
    assert cu.sell_count == 0
    assert cu.rebalance_sell_days == 0
    assert any(
        "Contribute-to-Underweight DCA never sells existing shares" in w
        for w in cu.warnings
    )
