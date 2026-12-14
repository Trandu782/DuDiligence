"""Unit tests for the five registered Axis 1 funding schedules and module isolation."""

from __future__ import annotations

import ast
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

# Importing core.strategy_lab registers all built-in funding schedules.
import core.strategy_lab as strategy_lab
from core.market_rules import DEFAULT_MARKET_RULES
from core.settings import UserSettings
from core.strategy_lab.cash_flows import simulate_cash_flow_strategy
from core.strategy_lab.funding import select_cadence_indices
from core.strategy_lab.interfaces import build_funding_schedule, funding_schedules


def _trading_dates(start: date, count: int) -> list[date]:
    result: list[date] = []
    cur = start
    while len(result) < count:
        if cur.weekday() < 5:
            result.append(cur)
        cur += timedelta(days=1)
    return result


def test_all_five_schedules_registered_with_json_schemas() -> None:
    assert strategy_lab.funding_schedules is funding_schedules
    ids = funding_schedules.list()
    expected = [
        "lump_sum",
        "fixed_dca",
        "contribute_underweight_dca",
        "dip_boosted_dca",
        "value_averaging",
    ]
    for schedule_id in expected:
        assert schedule_id in ids

    described = {info.id: info for info in funding_schedules.describe()}
    for schedule_id in expected:
        schema = described[schedule_id].parameter_schema
        assert schema is not None
        assert "properties" in schema


def test_budget_parity_between_lump_sum_and_dca_schedules() -> None:
    dates = _trading_dates(date(2025, 1, 2), 252)
    n_days = len(dates)
    prices = np.column_stack(
        [
            20_000.0 * (1.0005 ** np.arange(n_days)),
            50_000.0 * (1.0002 ** np.arange(n_days)),
        ]
    )
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.03)
    budget = 120_000_000.0
    target = np.array([0.5, 0.5], dtype=np.float64)

    configs: list[tuple[str, dict[str, object] | None]] = [
        ("lump_sum", None),
        ("fixed_dca", {"frequency": "monthly", "day_of_month": 1}),
        ("fixed_dca", {"frequency": "biweekly", "day_of_week": 0}),
        ("fixed_dca", {"frequency": "weekly", "day_of_week": 2}),
        ("contribute_underweight_dca", {"frequency": "monthly", "day_of_month": 5}),
    ]

    for sched_id, params in configs:
        sched = build_funding_schedule(sched_id, params)
        series = simulate_cash_flow_strategy(
            series_id=sched_id,
            label=sched_id,
            dates=dates,
            symbols=("FPT", "VCB"),
            prices=prices,
            total_budget_vnd=budget,
            funding_schedule=sched,
            target_weights=target,
            user_settings=settings,
            cash_yield_mode="zero",
        )
        assert series.metrics.total_budget_vnd == pytest.approx(budget, rel=1e-12)
        assert series.metrics.total_invested_vnd == pytest.approx(budget, rel=1e-12)
        assert series.metrics.ending_reserve_cash_vnd == pytest.approx(0.0, abs=1e-9)
        assert series.cumulative_contributed_vnd[-1] == pytest.approx(budget, rel=1e-12)
        if sched_id == "lump_sum":
            assert series.reserve_cash_vnd[0] == pytest.approx(0.0, abs=1e-9)
        if sched_id == "contribute_underweight_dca":
            assert sched.contribute_only is True
            assert all(tr.side == "buy" for tr in series.trades)
            assert series.metrics.total_tax_vnd == 0.0


def test_fixed_dca_explicit_periodic_amount_never_exceeds_reserve_cash() -> None:
    dates = _trading_dates(date(2025, 1, 2), 130)
    prices = np.full((len(dates), 1), 25_000.0, dtype=np.float64)
    settings = UserSettings(brokerage_fee_rate=Decimal("0"), risk_free_rate=0.0)

    sched = build_funding_schedule(
        "fixed_dca",
        {"frequency": "monthly", "day_of_month": 1, "periodic_amount": 30_000_000.0},
    )
    series = simulate_cash_flow_strategy(
        series_id="capped_dca",
        label="Capped DCA",
        dates=dates,
        symbols=("HPG",),
        prices=prices,
        total_budget_vnd=100_000_000.0,
        funding_schedule=sched,
        target_weights=np.array([1.0]),
        user_settings=settings,
        cash_yield_mode="zero",
    )

    amounts = [cf.amount_vnd for cf in series.cash_flows]
    assert amounts == pytest.approx([30_000_000.0, 30_000_000.0, 30_000_000.0, 10_000_000.0])
    assert series.metrics.total_invested_vnd == pytest.approx(100_000_000.0, rel=1e-12)
    assert series.metrics.ending_reserve_cash_vnd == pytest.approx(0.0, abs=1e-9)


def test_dip_boosted_dca_base_reserve_shares_triggers_and_cooldown() -> None:
    dates = _trading_dates(date(2025, 1, 2), 130)
    n_days = len(dates)
    settings = UserSettings(brokerage_fee_rate=Decimal("0"), risk_free_rate=0.0)
    budget = 100_000_000.0

    # Scenario 1: pure bull market -> deploys only base_share (75%), reserve_share (25%) stays idle
    bull_prices = (10_000.0 * (1.001 ** np.arange(n_days))).reshape(-1, 1)
    sched_bull = build_funding_schedule(
        "dip_boosted_dca",
        {
            "frequency": "monthly",
            "base_share": 0.75,
            "reserve_share": 0.25,
            "drawdown_thresholds": (-0.10, -0.20),
            "trigger_source": "benchmark",
        },
    )
    res_bull = simulate_cash_flow_strategy(
        series_id="dip_bull",
        label="Dip Bull",
        dates=dates,
        symbols=("FPT",),
        prices=bull_prices,
        benchmark_prices=bull_prices[:, 0],
        total_budget_vnd=budget,
        funding_schedule=sched_bull,
        target_weights=np.array([1.0]),
        user_settings=settings,
        cash_yield_mode="zero",
    )
    assert res_bull.metrics.total_invested_vnd == pytest.approx(75_000_000.0, rel=1e-12)
    assert res_bull.metrics.ending_reserve_cash_vnd == pytest.approx(25_000_000.0, rel=1e-12)
    assert not any(cf.kind == "dip_boost" for cf in res_bull.cash_flows)

    # Scenario 2: sudden -25% crash on day 40 breaches BOTH -10% and -20% simultaneously.
    # With cooldown_days=5, tier 1 fires on day 40 and tier 2 waits until day 45!
    crash_bench = np.full(n_days, 1_000.0, dtype=np.float64)
    crash_bench[40:] = 750.0  # -25% drawdown
    crash_prices = crash_bench.reshape(-1, 1) * 10.0

    sched_cooldown = build_funding_schedule(
        "dip_boosted_dca",
        {
            "frequency": "monthly",
            "base_share": 0.75,
            "reserve_share": 0.25,
            "drawdown_thresholds": (-0.10, -0.20),
            "trigger_source": "benchmark",
            "cooldown_days": 5,
        },
    )
    res_cd = simulate_cash_flow_strategy(
        series_id="dip_cd",
        label="Dip Cooldown",
        dates=dates,
        symbols=("FPT",),
        prices=crash_prices,
        benchmark_prices=crash_bench,
        total_budget_vnd=budget,
        funding_schedule=sched_cooldown,
        target_weights=np.array([1.0]),
        user_settings=settings,
        cash_yield_mode="zero",
    )
    assert res_cd.metrics.total_invested_vnd == pytest.approx(budget, rel=1e-12)
    assert res_cd.metrics.ending_reserve_cash_vnd == pytest.approx(0.0, abs=1e-9)
    dip_events = [cf for cf in res_cd.cash_flows if cf.kind == "dip_boost"]
    assert len(dip_events) == 2
    assert dip_events[0].date == dates[40]
    assert dip_events[1].date == dates[45]

    # Validation rejects mismatched base_share + reserve_share, positive or duplicate thresholds
    with pytest.raises(ValidationError):
        build_funding_schedule("dip_boosted_dca", {"base_share": 0.6, "reserve_share": 0.2})
    with pytest.raises(ValidationError):
        build_funding_schedule("dip_boosted_dca", {"drawdown_thresholds": (0.10,)})
    with pytest.raises(ValidationError):
        build_funding_schedule("dip_boosted_dca", {"drawdown_thresholds": (-0.10, -0.10)})


def test_value_averaging_target_path_cap_and_optional_excess_trim() -> None:
    dates = [
        date(2025, 1, 2),
        date(2025, 2, 3),
        date(2025, 3, 3),
        date(2025, 4, 1),
    ]
    # C_base = 40M / 4 = 10M. With g = 1%/month:
    # V_0* = 10M, V_1* = 10M * 1.01 + 10M = 20.1M, V_2* = 20.1M * 1.01 + 10M = 30.301M.
    # Month 1 price 10k -> deposit 10M (never stuck at 0!).
    # Month 2 price drops to 5k -> V_1^pre = 5M, required = 15.1M -> capped by max_contribution=12M!
    # Month 3 price surges to 25k -> V_2^pre = 85M >> 30.301M!
    prices = np.array([[10_000.0], [5_000.0], [25_000.0], [25_000.0]], dtype=np.float64)
    settings = UserSettings(brokerage_fee_rate=Decimal("0"), risk_free_rate=0.0)

    sched_hold = build_funding_schedule(
        "value_averaging",
        {
            "frequency": "monthly",
            "target_monthly_growth_pct": 0.01,
            "max_contribution": 12_000_000.0,
            "allow_selling_excess": False,
        },
    )
    res_hold = simulate_cash_flow_strategy(
        series_id="va_hold",
        label="VA Hold",
        dates=dates,
        symbols=("VNM",),
        prices=prices,
        total_budget_vnd=40_000_000.0,
        funding_schedule=sched_hold,
        target_weights=np.array([1.0]),
        user_settings=settings,
        cash_yield_mode="zero",
    )
    assert [cf.amount_vnd for cf in res_hold.cash_flows] == pytest.approx(
        [10_000_000.0, 12_000_000.0]
    )
    assert res_hold.metrics.ending_reserve_cash_vnd == pytest.approx(18_000_000.0, rel=1e-12)
    assert all(tr.side == "buy" for tr in res_hold.trades)

    # With allow_selling_excess=True: trims excess back to reserve_cash, conserving W_t
    sched_trim = build_funding_schedule(
        "value_averaging",
        {
            "frequency": "monthly",
            "target_monthly_growth_pct": 0.0,
            "max_contribution_multiplier": 2.0,
            "allow_selling_excess": True,
        },
    )
    res_trim = simulate_cash_flow_strategy(
        series_id="va_trim",
        label="VA Trim",
        dates=dates,
        symbols=("VNM",),
        prices=prices,
        total_budget_vnd=40_000_000.0,
        funding_schedule=sched_trim,
        target_weights=np.array([1.0]),
        user_settings=settings,
        market_rules=DEFAULT_MARKET_RULES,
        cash_yield_mode="zero",
    )
    withdrawals = [cf for cf in res_trim.cash_flows if cf.amount_vnd < 0.0]
    assert len(withdrawals) == 1
    assert withdrawals[0].date == dates[2]
    assert any(tr.side == "sell" for tr in res_trim.trades)
    assert res_trim.metrics.total_tax_vnd > 0.0
    # Two-bucket conservation holds even after excess trim back to reserve_cash!
    assert res_trim.metrics.net_profit_vnd == pytest.approx(
        res_trim.metrics.final_value_vnd - 40_000_000.0, rel=1e-12
    )


def test_select_cadence_indices_handles_weekends_and_holidays() -> None:
    dates = [
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),
        date(2025, 1, 13),
        date(2025, 2, 3),
    ]
    monthly = select_cadence_indices(dates, frequency="monthly", day_of_month=1)
    assert monthly == (0, 5)

    weekly_mon = select_cadence_indices(dates, frequency="weekly", day_of_week=0)
    assert weekly_mon == (0, 2, 4, 5)

    biweekly_mon = select_cadence_indices(dates, frequency="biweekly", day_of_week=0)
    assert biweekly_mon == (0, 4)


def test_strategy_lab_package_has_zero_banned_or_io_imports() -> None:
    """Enforce serverless pure-domain isolation across packages/core/core/strategy_lab/."""
    banned_roots = {
        "cvxpy",
        "sklearn",
        "scikit_learn",
        "torch",
        "fastapi",
        "starlette",
        "sqlalchemy",
        "alembic",
        "httpx",
        "requests",
        "urllib",
        "pandas",
        "apps",
        "data",
    }
    pkg_dir = Path(strategy_lab.__file__).resolve().parent
    py_files = sorted(pkg_dir.rglob("*.py"))
    assert len(py_files) >= 5

    violations: list[str] = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in banned_roots:
                        violations.append(f"{path.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in banned_roots:
                    violations.append(f"{path.name}: from {node.module} import ...")

    assert violations == []
