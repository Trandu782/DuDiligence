"""Unit tests for trend_filter_cash overlay and rebalance_trigger policies."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest
from pydantic import ValidationError

from core.strategy_lab.overlays import (
    RebalanceTrigger,
    TrendFilterCashOverlay,
    select_rebalance_indices,
)


def _trading_dates(start: date, count: int) -> list[date]:
    out: list[date] = []
    cur = start
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur)
        cur += timedelta(days=1)
    return out


def test_trend_filter_cash_benchmark_mode_strictly_causal() -> None:
    overlay = TrendFilterCashOverlay({"enabled": True, "scope": "benchmark", "sma_window": 20})
    targets = np.array([0.5, 0.5], dtype=np.float64)
    prices_hist = np.full((25, 2), 10_000.0, dtype=np.float64)

    # Warmup (< 20 days): stays risk-on.
    short_bench = np.linspace(1000.0, 800.0, 15)
    w_warm, warn = overlay.apply(
        targets, prices_history=prices_hist[:15], benchmark_history=short_bench
    )
    assert warn is None
    assert w_warm == pytest.approx([0.5, 0.5])

    # Benchmark above SMA at t - 1 -> stays risk-on.
    up_bench = np.linspace(1000.0, 1200.0, 25)
    w_on, _ = overlay.apply(targets, prices_history=prices_hist, benchmark_history=up_bench)
    assert w_on == pytest.approx([0.5, 0.5])

    # Benchmark below SMA at t - 1 -> rotates to 0% equity (100% cash).
    down_bench = np.concatenate([np.full(24, 1200.0), np.array([900.0])])
    w_off, _ = overlay.apply(targets, prices_history=prices_hist, benchmark_history=down_bench)
    assert w_off == pytest.approx([0.0, 0.0])

    # Missing benchmark warns and stays risk-on.
    w_nobench, warn_nobench = overlay.apply(
        targets, prices_history=prices_hist, benchmark_history=None
    )
    assert w_nobench == pytest.approx([0.5, 0.5])
    assert warn_nobench is not None


def test_trend_filter_cash_per_stock_reallocate_flag() -> None:
    # Stock 0 trending up (risk-on), Stock 1 below SMA (risk-off), Stock 2 trending up (risk-on).
    s0 = np.linspace(10_000.0, 12_000.0, 30)
    s1 = np.concatenate([np.full(29, 20_000.0), np.array([15_000.0])])
    s2 = np.linspace(30_000.0, 35_000.0, 30)
    prices_hist = np.column_stack([s0, s1, s2])
    targets = np.array([0.4, 0.4, 0.2], dtype=np.float64)

    # reallocate_cash=False: Stock 1 rotates to cash (0.4 cash), others unchanged.
    ov_cash = TrendFilterCashOverlay(
        {"enabled": True, "scope": "per_stock", "sma_window": 20, "reallocate_cash": False}
    )
    w_cash, _ = ov_cash.apply(targets, prices_history=prices_hist)
    assert w_cash == pytest.approx([0.4, 0.0, 0.2], abs=1e-12)

    # reallocate_cash=True: remaining risk-on stocks re-normalize to sum to 1.0.
    ov_realloc = TrendFilterCashOverlay(
        {"enabled": True, "scope": "per_stock", "sma_window": 20, "reallocate_cash": True}
    )
    w_realloc, _ = ov_realloc.apply(targets, prices_history=prices_hist)
    assert w_realloc == pytest.approx([2.0 / 3.0, 0.0, 1.0 / 3.0], abs=1e-12)

    # All stocks below SMA -> 0% equity even when reallocate_cash=True.
    all_down = np.column_stack([s1, s1, s1])
    w_all_off, _ = ov_realloc.apply(targets, prices_history=all_down)
    assert w_all_off == pytest.approx([0.0, 0.0, 0.0], abs=1e-12)


def test_trend_filter_sma_window_bounds() -> None:
    with pytest.raises(ValidationError):
        TrendFilterCashOverlay({"enabled": True, "sma_window": 10})
    with pytest.raises(ValidationError):
        TrendFilterCashOverlay({"enabled": True, "sma_window": 350})


def test_calendar_rebalance_indices_all_frequencies() -> None:
    dates = _trading_dates(date(2024, 1, 2), 300)
    weekly = select_rebalance_indices(dates, frequency="weekly")
    biweekly = select_rebalance_indices(dates, frequency="biweekly")
    monthly = select_rebalance_indices(dates, frequency="monthly")
    quarterly = select_rebalance_indices(dates, frequency="quarterly")
    annual = select_rebalance_indices(dates, frequency="annual")

    assert len(weekly) > len(biweekly) > len(monthly) > len(quarterly) > len(annual)
    assert len(annual) == 2  # 2024 and 2025
    assert len(quarterly) == 5  # Q1..Q4 2024 + Q1 2025


def test_calendar_rebalance_indices_relative_to_start_month() -> None:
    # 2025-12-01 through 2026-12-01 (1 full year starting in December)
    dates: list[date] = []
    cur = date(2025, 12, 1)
    while cur <= date(2026, 12, 1):
        if cur.weekday() < 5:
            dates.append(cur)
        cur += timedelta(days=1)

    quarterly = select_rebalance_indices(dates, frequency="quarterly")
    annual = select_rebalance_indices(dates, frequency="annual")

    assert [(dates[i].year, dates[i].month) for i in quarterly] == [
        (2025, 12),
        (2026, 3),
        (2026, 6),
        (2026, 9),
        (2026, 12),
    ]
    assert [(dates[i].year, dates[i].month) for i in annual] == [
        (2025, 12),
        (2026, 12),
    ]


def test_threshold_band_trigger_and_turnover_cap() -> None:
    trigger = RebalanceTrigger({"mode": "threshold_band", "drift_band": 0.05})
    symbols = ("FPT", "VCB")
    target = np.array([0.5, 0.5], dtype=np.float64)

    # Inside band (drift 0.03 <= 0.05): does not trigger.
    triggered, eff = trigger.evaluate_threshold_band(
        symbols=symbols,
        current_weights=np.array([0.53, 0.47]),
        target_weights=target,
        total_value=100_000_000.0,
    )
    assert triggered is False
    assert eff == pytest.approx([0.53, 0.47])

    # Outside band (drift 0.08 > 0.05): triggers back to target.
    triggered2, eff2 = trigger.evaluate_threshold_band(
        symbols=symbols,
        current_weights=np.array([0.58, 0.42]),
        target_weights=target,
        total_value=100_000_000.0,
    )
    assert triggered2 is True
    assert eff2 == pytest.approx([0.5, 0.5])

    # With turnover_cap=0.10, gross turnover |delta_0| + |delta_1| is capped at 0.10.
    capped = RebalanceTrigger(
        {"mode": "threshold_band", "drift_band": 0.05, "turnover_cap": 0.10}
    )
    triggered3, eff3 = capped.evaluate_threshold_band(
        symbols=symbols,
        current_weights=np.array([0.70, 0.30]),
        target_weights=target,
        total_value=100_000_000.0,
    )
    assert triggered3 is True
    assert np.sum(np.abs(eff3 - np.array([0.70, 0.30]))) == pytest.approx(0.10, abs=1e-9)
