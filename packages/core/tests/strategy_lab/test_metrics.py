"""Unit tests for XIRR, TWR, and Sharpe parity metrics."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest

from core.risk._math import annualized_volatility, mean_return
from core.settings import UserSettings
from core.strategy_lab.cash_flows import simulate_cash_flow_strategy
from core.strategy_lab.funding import (
    DipBoostedDcaSchedule,
    FixedDcaSchedule,
    LumpSumSchedule,
)
from core.strategy_lab.metrics import compute_twr_series, compute_xirr


def _trading_dates(start: date, count: int) -> list[date]:
    """Generate ``count`` consecutive weekday dates starting on ``start``."""
    result: list[date] = []
    cur = start
    while len(result) < count:
        if cur.weekday() < 5:
            result.append(cur)
        cur += timedelta(days=1)
    return result


# -- XIRR tests --------------------------------------------------------------


def test_xirr_exact_one_year_and_two_year_examples() -> None:
    r_1y = compute_xirr([(date(2024, 1, 1), -100_000_000.0), (date(2024, 12, 31), 110_000_000.0)])
    assert r_1y is not None
    assert r_1y == pytest.approx(0.10, rel=1e-9)

    r_2y = compute_xirr([(date(2023, 1, 1), -100_000_000.0), (date(2024, 12, 31), 121_000_000.0)])
    assert r_2y is not None
    assert r_2y == pytest.approx(0.10, rel=1e-9)


def test_xirr_matches_excel_classic_irregular_cash_flows() -> None:
    flows = [
        (date(2008, 1, 1), -10_000.0),
        (date(2008, 3, 1), 2_750.0),
        (date(2008, 10, 30), 4_250.0),
        (date(2009, 2, 15), 3_250.0),
        (date(2009, 4, 1), 2_750.0),
    ]
    rate = compute_xirr(flows)
    assert rate is not None
    assert rate == pytest.approx(0.3733625335, rel=1e-7)


def test_xirr_negative_and_extreme_returns() -> None:
    r_neg = compute_xirr([(date(2025, 1, 1), -100.0), (date(2026, 1, 1), 50.0)])
    assert r_neg is not None
    assert r_neg == pytest.approx(-0.50, rel=1e-9)

    r_deep = compute_xirr([(date(2025, 1, 1), -100.0), (date(2026, 1, 1), 5.0)])
    assert r_deep is not None
    assert r_deep == pytest.approx(-0.95, rel=1e-9)

    r_high = compute_xirr([(date(2025, 1, 1), -100.0), (date(2026, 1, 1), 600.0)])
    assert r_high is not None
    assert r_high == pytest.approx(5.0, rel=1e-9)


def test_xirr_aggregates_same_day_flows_and_uses_deployed_terminal_value() -> None:
    flows = [
        (date(2025, 1, 1), -60.0),
        (date(2025, 1, 1), -40.0),
        (date(2026, 1, 1), 100.0),
    ]
    rate = compute_xirr(flows)
    assert rate is not None
    assert rate == pytest.approx(0.0, abs=1e-12)

    # Regression: undeployed reserve_cash must NOT inflate XIRR on a flat 0% stock.
    dates = _trading_dates(date(2025, 1, 2), 65)
    prices = np.full((len(dates), 1), 20_000.0, dtype=np.float64)
    zero_cost = UserSettings(brokerage_fee_rate=Decimal("0"), risk_free_rate=0.0)
    res = simulate_cash_flow_strategy(
        series_id="flat_dip",
        label="Flat Dip",
        dates=dates,
        symbols=("FPT",),
        prices=prices,
        benchmark_prices=prices[:, 0],
        total_budget_vnd=100_000_000.0,
        funding_schedule=DipBoostedDcaSchedule({"base_share": 0.75, "reserve_share": 0.25}),
        target_weights=np.array([1.0]),
        user_settings=zero_cost,
        cash_yield_mode="zero",
    )
    assert res.metrics.ending_reserve_cash_vnd == pytest.approx(25_000_000.0, rel=1e-12)
    assert res.metrics.xirr is not None
    assert res.metrics.xirr == pytest.approx(0.0, abs=1e-12)


def test_xirr_graceful_none_on_invalid_or_degenerate_inputs() -> None:
    assert compute_xirr([]) is None
    assert compute_xirr([(date(2025, 1, 1), -100.0)]) is None
    assert compute_xirr([(date(2025, 1, 1), -100.0), (date(2025, 1, 1), 120.0)]) is None
    assert compute_xirr([(date(2025, 1, 1), -100.0), (date(2026, 1, 1), -50.0)]) is None
    assert compute_xirr([(date(2025, 1, 1), 100.0), (date(2026, 1, 1), 50.0)]) is None
    assert compute_xirr([(date(2025, 1, 1), -100.0), (date(2026, 1, 1), 0.0)]) is None
    assert compute_xirr([(date(2025, 1, 1), -100.0), (date(2026, 1, 1), float("nan"))]) is None


# -- TWR & Sharpe parity tests -----------------------------------------------


def test_twr_invariant_to_external_cash_flows_on_constant_return_series() -> None:
    daily_r = 0.0008
    n_days = 253
    dates = _trading_dates(date(2025, 1, 2), n_days)
    prices = (10_000.0 * (1.0 + daily_r) ** np.arange(n_days)).reshape(-1, 1)

    zero_cost = UserSettings(brokerage_fee_rate=Decimal("0"), risk_free_rate=0.03)
    target = np.array([1.0], dtype=np.float64)

    lump = simulate_cash_flow_strategy(
        series_id="lump",
        label="Lump Sum",
        dates=dates,
        symbols=("FPT",),
        prices=prices,
        total_budget_vnd=120_000_000.0,
        funding_schedule=LumpSumSchedule(),
        target_weights=target,
        user_settings=zero_cost,
        lot_mode="fractional",
    )
    dca = simulate_cash_flow_strategy(
        series_id="dca",
        label="Monthly DCA",
        dates=dates,
        symbols=("FPT",),
        prices=prices,
        total_budget_vnd=120_000_000.0,
        funding_schedule=FixedDcaSchedule({"frequency": "monthly", "day_of_month": 1}),
        target_weights=target,
        user_settings=zero_cost,
        lot_mode="fractional",
    )

    expected_twr = (1.0 + daily_r) ** 252 - 1.0
    assert lump.metrics.twr == pytest.approx(expected_twr, rel=1e-9)
    assert dca.metrics.twr == pytest.approx(expected_twr, rel=1e-9)
    assert np.allclose(lump.twr_growth_100, dca.twr_growth_100, rtol=1e-9, atol=1e-9)
    assert lump.metrics.annualized_volatility == pytest.approx(0.0, abs=1e-12)
    assert dca.metrics.annualized_volatility == pytest.approx(0.0, abs=1e-12)
    assert lump.metrics.sharpe is None
    assert dca.metrics.sharpe is None
    assert lump.metrics.max_drawdown == pytest.approx(0.0, abs=1e-12)
    assert dca.metrics.max_drawdown == pytest.approx(0.0, abs=1e-12)


def test_twr_and_sharpe_parity_with_core_backtest_math() -> None:
    rng = np.random.default_rng(42)
    n_days = 120
    dates = _trading_dates(date(2025, 1, 2), n_days)
    raw_returns = rng.normal(loc=0.0005, scale=0.015, size=n_days - 1)
    raw_returns[40:55] = -0.02
    price_path = np.empty(n_days, dtype=np.float64)
    price_path[0] = 50_000.0
    price_path[1:] = 50_000.0 * np.cumprod(1.0 + raw_returns)
    prices = price_path.reshape(-1, 1)

    rf = 0.03
    zero_cost = UserSettings(brokerage_fee_rate=Decimal("0"), risk_free_rate=rf)
    target = np.array([1.0], dtype=np.float64)

    lump = simulate_cash_flow_strategy(
        series_id="lump",
        label="Lump Sum",
        dates=dates,
        symbols=("VCB",),
        prices=prices,
        total_budget_vnd=100_000_000.0,
        funding_schedule=LumpSumSchedule(),
        target_weights=target,
        user_settings=zero_cost,
        lot_mode="fractional",
    )
    dca = simulate_cash_flow_strategy(
        series_id="dca",
        label="Weekly DCA",
        dates=dates,
        symbols=("VCB",),
        prices=prices,
        total_budget_vnd=100_000_000.0,
        funding_schedule=FixedDcaSchedule({"frequency": "weekly", "day_of_week": 0}),
        target_weights=target,
        user_settings=zero_cost,
        lot_mode="fractional",
    )

    # Exact Sharpe parity with core.backtest._sim.py: (mean_return(r, 252) - r_f) / vol
    expected_vol = annualized_volatility(raw_returns, 252)
    expected_sharpe = (mean_return(raw_returns, 252) - rf) / expected_vol

    assert np.allclose(lump.twr_growth_100, dca.twr_growth_100, rtol=1e-9)
    assert np.allclose(lump.drawdown, dca.drawdown, rtol=1e-9, atol=1e-12)
    assert lump.metrics.twr == pytest.approx(dca.metrics.twr, rel=1e-9)
    assert lump.metrics.annualized_volatility == pytest.approx(expected_vol, rel=1e-9)
    assert dca.metrics.annualized_volatility == pytest.approx(expected_vol, rel=1e-9)
    assert lump.metrics.sharpe is not None and dca.metrics.sharpe is not None
    assert lump.metrics.sharpe == pytest.approx(expected_sharpe, rel=1e-9)
    assert dca.metrics.sharpe == pytest.approx(expected_sharpe, rel=1e-9)
    assert lump.metrics.max_drawdown == pytest.approx(dca.metrics.max_drawdown, rel=1e-9)
    assert lump.metrics.max_drawdown > 0.20


def test_compute_twr_series_handles_zero_denominator_and_two_stage() -> None:
    # Leading zero-deployed days + start-of-day transfer formula (flow_weight=1.0)
    values = [0.0, 0.0, 110.0, 121.0]
    flows = [0.0, 0.0, 100.0, 0.0]
    res_sod = compute_twr_series(values, flows, flow_weight=1.0, risk_free_rate=0.0)
    assert np.all(np.isfinite(res_sod.daily_returns))
    assert np.allclose(res_sod.daily_returns, [0.0, 0.0, 0.10, 0.10], atol=1e-12)

    # Full withdrawal making P_{t-1} + CF_t == 0 safely yields 0.0 return (no ZeroDivisionError)
    res_zero_denom = compute_twr_series(
        [100.0, 0.0, 0.0], [100.0, -100.0, 0.0], flow_weight=1.0
    )
    assert np.all(np.isfinite(res_zero_denom.daily_returns))
    assert res_zero_denom.daily_returns[1] == 0.0

    # Two-stage linking handles a huge deposit incurring 1% fee on a tiny prior balance.
    pre_values = [0.0, 110.0, 1_210.0]
    post_values = [100.0, 1_100.0, 1_210.0]
    res_two = compute_twr_series(
        post_values, [100.0, 1_000.0, 0.0], pre_flow_values=pre_values
    )
    expected_r1 = 1.1 * (1_100.0 / 1_110.0) - 1.0
    assert res_two.daily_returns[1] == pytest.approx(expected_r1, rel=1e-12)
    assert res_two.daily_returns[2] == pytest.approx(0.10, rel=1e-12)

    with pytest.raises(ValueError, match="flow_weight"):
        compute_twr_series(values, flows, flow_weight=1.5)
    with pytest.raises(ValueError, match="equal length"):
        compute_twr_series(values, [100.0])
