"""Unit tests for the 7 registered Axis 2 allocation strategies and causality."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest
from pydantic import ValidationError

import core.strategy_lab as strategy_lab
from core.settings import UserSettings
from core.strategy_lab.interfaces import (
    MIN_ELIGIBLE_OBSERVATIONS,
    AllocationContext,
    FundamentalSnapshot,
    allocation_strategies,
    build_allocation_strategy,
)


def _make_returns_and_prices(
    n_days: int,
    daily_means: tuple[float, ...],
    daily_vols: tuple[float, ...],
    *,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    n_assets = len(daily_means)
    returns = np.full((n_days, n_assets), np.nan, dtype=np.float64)
    prices = np.full((n_days, n_assets), 20_000.0, dtype=np.float64)
    for t in range(1, n_days):
        shocks = rng.normal(loc=daily_means, scale=daily_vols)
        returns[t] = shocks
        prices[t] = prices[t - 1] * (1.0 + shocks)
    return prices, returns


def _ctx(
    symbols: tuple[str, ...],
    prices_hist: np.ndarray,
    returns_hist: np.ndarray,
    *,
    day_index: int | None = None,
    current_date: date | None = None,
    sectors: dict[str, str] | None = None,
    risk_free_rate: float = 0.03,
    fundamental_snapshots: dict[str, tuple[FundamentalSnapshot, ...]] | None = None,
) -> AllocationContext:
    idx = prices_hist.shape[0] if day_index is None else day_index
    return AllocationContext(
        day_index=idx,
        current_date=current_date or (date(2025, 1, 2) + timedelta(days=idx)),
        symbols=symbols,
        prices_history=prices_hist,
        returns_history=returns_hist,
        current_weights=np.zeros(len(symbols), dtype=np.float64),
        user_settings=UserSettings(
            brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=risk_free_rate
        ),
        sectors=sectors,
        fundamental_snapshots=fundamental_snapshots,
    )


def test_all_seven_allocations_registered_with_json_schemas() -> None:
    assert strategy_lab.allocation_strategies is allocation_strategies
    ids = allocation_strategies.list()
    expected = [
        "equal_weight",
        "min_variance",
        "max_sharpe",
        "inverse_volatility",
        "custom_weights",
        "momentum_top_k",
        "low_volatility_top_k",
        "quality_value_top_k",
    ]
    for alloc_id in expected:
        assert alloc_id in ids

    described = {info.id: info for info in allocation_strategies.describe()}
    for alloc_id in expected:
        schema = described[alloc_id].parameter_schema
        assert schema is not None
        assert "properties" in schema


def test_equal_weight_excludes_ineligible_late_listing_ticker() -> None:
    prices, returns = _make_returns_and_prices(
        100, (0.0004, 0.0004, 0.0004), (0.01, 0.01, 0.01)
    )
    # Third ticker has only 20 finite returns (< 60).
    returns[:80, 2] = np.nan
    strat = build_allocation_strategy("equal_weight", None)
    weights = strat.target_weights(_ctx(("FPT", "VCB", "NEW"), prices, returns))
    assert weights == pytest.approx([0.5, 0.5, 0.0], abs=1e-12)


def test_custom_weights_normalizes_and_validates() -> None:
    prices, returns = _make_returns_and_prices(80, (0.0, 0.0, 0.0), (0.01, 0.01, 0.01))
    strat = build_allocation_strategy(
        "custom_weights",
        {"weights": {"fpt": 3.0, "vcb": 1.0, "UNUSED": 5.0}},
    )
    weights = strat.target_weights(_ctx(("FPT", "VCB", "HPG"), prices, returns))
    assert weights == pytest.approx([0.75, 0.25, 0.0], abs=1e-12)

    # Zero matching weights falls back to 1/N with warning.
    fallback_strat = build_allocation_strategy("custom_weights", {"weights": {"OTHER": 1.0}})
    fb_weights = fallback_strat.target_weights(_ctx(("FPT", "VCB"), prices[:, :2], returns[:, :2]))
    assert fb_weights == pytest.approx([0.5, 0.5], abs=1e-12)
    assert getattr(fallback_strat, "last_warning", None) is not None

    with pytest.raises(ValidationError):
        build_allocation_strategy("custom_weights", {"weights": {"FPT": -0.1}})


def test_min_variance_max_sharpe_and_inverse_volatility_respect_constraints() -> None:
    prices, returns = _make_returns_and_prices(
        180,
        daily_means=(0.0002, 0.0018, 0.0005),
        daily_vols=(0.005, 0.025, 0.015),
        seed=7,
    )
    symbols = ("LOWV", "HIGHR", "MID")
    sectors = {"LOWV": "Bank", "HIGHR": "Tech", "MID": "Bank"}
    context = _ctx(symbols, prices, returns, sectors=sectors)

    # min_variance concentrates heavily in lowest-vol ticker when unconstrained.
    mv = build_allocation_strategy("min_variance", {"lookback_days": 160})
    w_mv = mv.target_weights(context)
    assert np.sum(w_mv) == pytest.approx(1.0, abs=1e-6)
    assert w_mv[0] > w_mv[1]

    # max_weight cap respected.
    mv_capped = build_allocation_strategy(
        "min_variance", {"lookback_days": 160, "max_weight": 0.45}
    )
    w_mv_cap = mv_capped.target_weights(context)
    assert float(np.max(w_mv_cap)) <= 0.45 + 1e-3
    assert np.sum(w_mv_cap) == pytest.approx(1.0, abs=1e-6)

    # max_sector_weight respected (Bank = LOWV + MID <= 0.60).
    mv_sec = build_allocation_strategy(
        "min_variance", {"lookback_days": 160, "max_sector_weight": 0.60}
    )
    w_mv_sec = mv_sec.target_weights(context)
    assert (w_mv_sec[0] + w_mv_sec[2]) <= 0.60 + 1e-3

    # max_sharpe favors high-return ticker.
    ms = build_allocation_strategy("max_sharpe", {"lookback_days": 160})
    w_ms = ms.target_weights(context)
    assert np.sum(w_ms) == pytest.approx(1.0, abs=1e-6)
    assert np.all(w_ms >= -1e-9)

    # inverse_volatility matches analytical 1/sigma_i when unconstrained.
    iv = build_allocation_strategy("inverse_volatility", {"lookback_days": 160})
    w_iv = iv.target_weights(context)
    vols = np.std(returns[-160:], axis=0, ddof=1)
    expected_iv = (1.0 / vols) / np.sum(1.0 / vols)
    assert w_iv == pytest.approx(expected_iv, abs=1e-2)
    assert w_iv[0] > w_iv[2] > w_iv[1]


def test_momentum_top_k_respects_skip_days_and_weighting() -> None:
    n_days = 140
    returns = np.full((n_days, 4), np.nan, dtype=np.float64)
    # Days 1..119 (before skip_days=20): A=+0.3%/day, B=+0.2%/day, C=+0.05%/day, D=-0.1%/day
    returns[1:120, 0] = 0.003
    returns[1:120, 1] = 0.002
    returns[1:120, 2] = 0.0005
    returns[1:120, 3] = -0.001
    # Add tiny noise so volatilities are distinct (A more volatile than B).
    rng = np.random.default_rng(11)
    returns[1:120, 0] += rng.normal(0.0, 0.02, size=119)
    returns[1:120, 1] += rng.normal(0.0, 0.005, size=119)
    # In the skipped last 20 days, D spikes massively while A dips.
    returns[120:, 0] = -0.005
    returns[120:, 1] = 0.0
    returns[120:, 2] = 0.0
    returns[120:, 3] = 0.05

    prices = np.ones((n_days, 4), dtype=np.float64) * 10_000.0
    for t in range(1, n_days):
        prices[t] = prices[t - 1] * (1.0 + returns[t])

    context = _ctx(("A", "B", "C", "D"), prices, returns)

    # With skip_days=20, D's recent spike is excluded, so A and B win.
    mom_eq = build_allocation_strategy(
        "momentum_top_k",
        {"lookback_days": 126, "skip_days": 20, "top_k": 2, "weighting": "equal"},
    )
    w_eq = mom_eq.target_weights(context)
    assert w_eq == pytest.approx([0.5, 0.5, 0.0, 0.0], abs=1e-12)

    # Inverse-vol weighting gives lower-vol B higher weight than higher-vol A.
    mom_iv = build_allocation_strategy(
        "momentum_top_k",
        {"lookback_days": 126, "skip_days": 20, "top_k": 2, "weighting": "inverse_volatility"},
    )
    w_iv = mom_iv.target_weights(context)
    assert w_iv[1] > w_iv[0] > 0.0
    assert w_iv[2] == 0.0 and w_iv[3] == 0.0
    assert np.sum(w_iv) == pytest.approx(1.0, abs=1e-12)

    with pytest.raises(ValidationError):
        build_allocation_strategy("momentum_top_k", {"lookback_days": 60, "skip_days": 60})


def test_low_volatility_top_k_selects_lowest_vol_tickers() -> None:
    prices, returns = _make_returns_and_prices(
        150,
        daily_means=(0.0001, 0.0001, 0.0001, 0.0001),
        daily_vols=(0.030, 0.006, 0.018, 0.010),
        seed=99,
    )
    context = _ctx(("V1", "V2", "V3", "V4"), prices, returns)

    lv_eq = build_allocation_strategy(
        "low_volatility_top_k",
        {"lookback_days": 126, "top_k": 2, "weighting": "equal"},
    )
    w_eq = lv_eq.target_weights(context)
    # Lowest vols are V2 (0.006) and V4 (0.010).
    assert w_eq == pytest.approx([0.0, 0.5, 0.0, 0.5], abs=1e-12)

    lv_iv = build_allocation_strategy(
        "low_volatility_top_k",
        {"lookback_days": 126, "top_k": 2, "weighting": "inverse_volatility"},
    )
    w_iv = lv_iv.target_weights(context)
    assert w_iv[1] > w_iv[3] > 0.0
    assert w_iv[0] == 0.0 and w_iv[2] == 0.0
    assert np.sum(w_iv) == pytest.approx(1.0, abs=1e-12)


@pytest.mark.parametrize(
    "alloc_id",
    [
        "min_variance",
        "max_sharpe",
        "inverse_volatility",
        "momentum_top_k",
        "low_volatility_top_k",
        "quality_value_top_k",
    ],
)
def test_short_history_falls_back_to_equal_weight_with_warning(alloc_id: str) -> None:
    prices, returns = _make_returns_and_prices(
        MIN_ELIGIBLE_OBSERVATIONS - 10,
        (0.0005, 0.001, 0.0002),
        (0.01, 0.02, 0.015),
    )
    strat = build_allocation_strategy(alloc_id, None)
    weights = strat.target_weights(_ctx(("A", "B", "C"), prices, returns))
    assert weights == pytest.approx([1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0], abs=1e-12)
    assert getattr(strat, "last_warning", None) is not None


def test_quality_value_top_k_reporting_lag_q4_90d_and_q1_q3_45d() -> None:
    prices, returns = _make_returns_and_prices(90, (0.0002, 0.0002), (0.01, 0.01))
    symbols = ("AAA", "BBB")
    strat = build_allocation_strategy(
        "quality_value_top_k",
        {"top_k": 1, "value_metric": "pe", "scoring": "rank", "weighting": "equal"},
    )

    # Prior Q3 2023 (visible from 2023-11-14): AAA is stronger than BBB.
    # Q4/FY 2023 (period_end=2023-12-31): BBB overtakes AAA, but MUST stay invisible
    # until 2023-12-31 + 90 days = 2024-03-30 (2024 is a leap year).
    q4_snaps = {
        "AAA": (
            FundamentalSnapshot(
                symbol="AAA",
                period_end=date(2023, 9, 30),
                period_type="quarter",
                roe=22.0,
                pe=10.0,
                pb=1.5,
            ),
            FundamentalSnapshot(
                symbol="AAA",
                period_end=date(2023, 12, 31),
                period_type="annual",
                roe=8.0,
                pe=25.0,
                pb=3.5,
            ),
        ),
        "BBB": (
            FundamentalSnapshot(
                symbol="BBB",
                period_end=date(2023, 9, 30),
                period_type="quarter",
                roe=10.0,
                pe=20.0,
                pb=3.0,
            ),
            FundamentalSnapshot(
                symbol="BBB",
                period_end=date(2023, 12, 31),
                period_type="quarter",  # Q4 quarter-end also requires 90-day lag
                roe=30.0,
                pe=7.0,
                pb=1.1,
            ),
        ),
    }

    # Day 89 after 2023-12-31 -> 2024-03-29: Q4/FY still invisible, AAA wins.
    w_day89 = strat.target_weights(
        _ctx(
            symbols,
            prices,
            returns,
            current_date=date(2024, 3, 29),
            fundamental_snapshots=q4_snaps,
        )
    )
    assert w_day89 == pytest.approx([1.0, 0.0], abs=1e-12)

    # Day 90 after 2023-12-31 -> 2024-03-30: Q4/FY becomes visible, BBB wins.
    w_day90 = strat.target_weights(
        _ctx(
            symbols,
            prices,
            returns,
            current_date=date(2024, 3, 30),
            fundamental_snapshots=q4_snaps,
        )
    )
    assert w_day90 == pytest.approx([0.0, 1.0], abs=1e-12)

    # Q1-Q3 45-day lag check: Q1 2024 (2024-03-31) flips leadership back to AAA.
    # 2024-03-31 + 44 days = 2024-05-14 (invisible); +45 days = 2024-05-15 (visible).
    q1_snaps = {
        "AAA": (
            *q4_snaps["AAA"],
            FundamentalSnapshot(
                symbol="AAA",
                period_end=date(2024, 3, 31),
                period_type="quarter",
                roe=35.0,
                pe=6.0,
                pb=1.0,
            ),
        ),
        "BBB": (
            *q4_snaps["BBB"],
            FundamentalSnapshot(
                symbol="BBB",
                period_end=date(2024, 3, 31),
                period_type="quarter",
                roe=9.0,
                pe=24.0,
                pb=3.0,
            ),
        ),
    }
    w_day44 = strat.target_weights(
        _ctx(
            symbols,
            prices,
            returns,
            current_date=date(2024, 5, 14),
            fundamental_snapshots=q1_snaps,
        )
    )
    assert w_day44 == pytest.approx([0.0, 1.0], abs=1e-12)

    w_day45 = strat.target_weights(
        _ctx(
            symbols,
            prices,
            returns,
            current_date=date(2024, 5, 15),
            fundamental_snapshots=q1_snaps,
        )
    )
    assert w_day45 == pytest.approx([1.0, 0.0], abs=1e-12)


def test_quality_value_top_k_negative_pe_exclusion_weighting_and_caps() -> None:
    prices, returns = _make_returns_and_prices(
        140,
        daily_means=(0.0002, 0.0002, 0.0002, 0.0002),
        daily_vols=(0.025, 0.008, 0.015, 0.012),
        seed=23,
    )
    symbols = ("LOSS", "QUAL1", "QUAL2", "EXPENSIVE")
    sectors = {"LOSS": "Tech", "QUAL1": "Bank", "QUAL2": "Bank", "EXPENSIVE": "Consumer"}
    snaps = {
        # Negative P/E must be excluded when ranking by P/E despite high ROE
        "LOSS": (
            FundamentalSnapshot(
                symbol="LOSS",
                period_end=date(2024, 6, 30),
                period_type="quarter",
                roe=40.0,
                pe=-5.0,
                pb=0.9,
            ),
        ),
        "QUAL1": (
            FundamentalSnapshot(
                symbol="QUAL1",
                period_end=date(2024, 6, 30),
                period_type="quarter",
                roe=24.0,
                pe=9.0,
                pb=1.4,
            ),
        ),
        "QUAL2": (
            FundamentalSnapshot(
                symbol="QUAL2",
                period_end=date(2024, 6, 30),
                period_type="quarter",
                roe=21.0,
                pe=10.5,
                pb=1.6,
            ),
        ),
        "EXPENSIVE": (
            FundamentalSnapshot(
                symbol="EXPENSIVE",
                period_end=date(2024, 6, 30),
                period_type="quarter",
                roe=12.0,
                pe=28.0,
                pb=4.2,
            ),
        ),
    }
    eval_date = date(2024, 9, 1)  # > 2024-06-30 + 45 days

    # Top-2 with inverse_vol: selects QUAL1 and QUAL2, excludes LOSS; QUAL1 has lower vol.
    strat_iv = build_allocation_strategy(
        "quality_value_top_k",
        {"top_k": 2, "value_metric": "pe", "scoring": "zscore", "weighting": "inverse_vol"},
    )
    w_iv = strat_iv.target_weights(
        _ctx(
            symbols,
            prices,
            returns,
            current_date=eval_date,
            sectors=sectors,
            fundamental_snapshots=snaps,
        )
    )
    assert w_iv[0] == 0.0  # LOSS excluded
    assert w_iv[3] == 0.0
    assert w_iv[1] > w_iv[2] > 0.0
    assert np.sum(w_iv) == pytest.approx(1.0, abs=1e-12)

    # max_weight + max_sector_weight caps across Top-3 (QUAL1/QUAL2 Bank, EXPENSIVE Consumer).
    strat_capped = build_allocation_strategy(
        "quality_value_top_k",
        {
            "top_k": 3,
            "value_metric": "pe",
            "weighting": "equal",
            "max_weight": 0.45,
            "max_sector_weight": 0.55,
        },
    )
    w_cap = strat_capped.target_weights(
        _ctx(
            symbols,
            prices,
            returns,
            current_date=eval_date,
            sectors=sectors,
            fundamental_snapshots=snaps,
        )
    )
    assert w_cap[0] == 0.0
    assert float(np.max(w_cap)) <= 0.45 + 1e-9
    assert (w_cap[1] + w_cap[2]) <= 0.55 + 1e-9
    assert np.sum(w_cap) == pytest.approx(1.0, abs=1e-9)


def test_quality_value_top_k_coverage_warning_and_fallback() -> None:
    prices, returns = _make_returns_and_prices(90, (0.0002, 0.0002, 0.0002), (0.01, 0.01, 0.01))
    symbols = ("FPT", "VCB", "NODATA")
    partial_snaps = {
        "FPT": (
            FundamentalSnapshot(
                symbol="FPT",
                period_end=date(2024, 3, 31),
                period_type="quarter",
                roe=25.0,
                pe=14.0,
                pb=3.0,
            ),
        ),
        "VCB": (
            FundamentalSnapshot(
                symbol="VCB",
                period_end=date(2024, 3, 31),
                period_type="quarter",
                roe=20.0,
                pe=12.0,
                pb=2.4,
            ),
        ),
    }

    strat = build_allocation_strategy("quality_value_top_k", {"top_k": 2, "value_metric": "pe"})
    w_partial = strat.target_weights(
        _ctx(
            symbols,
            prices,
            returns,
            current_date=date(2024, 6, 1),
            fundamental_snapshots=partial_snaps,
        )
    )
    assert w_partial == pytest.approx([0.5, 0.5, 0.0], abs=1e-12)
    warn = getattr(strat, "last_warning", None)
    assert isinstance(warn, str) and "NODATA" in warn

    # Before lag elapses (2024-04-20 < 2024-03-31 + 45 days): zero eligible -> 1/N fallback.
    w_empty = strat.target_weights(
        _ctx(
            symbols,
            prices,
            returns,
            current_date=date(2024, 4, 20),
            fundamental_snapshots=partial_snaps,
        )
    )
    assert w_empty == pytest.approx([1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0], abs=1e-12)
    warn_empty = getattr(strat, "last_warning", None)
    assert isinstance(warn_empty, str) and "coverage gap" in warn_empty.lower()
