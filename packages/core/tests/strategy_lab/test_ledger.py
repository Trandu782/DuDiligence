"""Unit tests for two-bucket PortfolioLedger, cash_flows, and VN market mechanics."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest

from core.market_rules import DEFAULT_MARKET_RULES
from core.settings import UserSettings
from core.strategy_lab.cash_flows import PortfolioLedger, simulate_cash_flow_strategy
from core.strategy_lab.funding import FixedDcaSchedule, LumpSumSchedule
from core.strategy_lab.interfaces import StrategyLabError
from core.strategy_lab.ledger import (
    PortfolioLedger as LedgerShimPortfolioLedger,
)
from core.strategy_lab.ledger import (
    simulate_cash_flow_strategy as ledger_shim_simulate,
)


def _trading_dates(start: date, count: int) -> list[date]:
    result: list[date] = []
    cur = start
    while len(result) < count:
        if cur.weekday() < 5:
            result.append(cur)
        cur += timedelta(days=1)
    return result


def test_ledger_shim_reexports_canonical_cash_flows_module() -> None:
    assert LedgerShimPortfolioLedger is PortfolioLedger
    assert ledger_shim_simulate is simulate_cash_flow_strategy


def test_two_bucket_wealth_conservation_and_w0_equals_budget() -> None:
    dates = _trading_dates(date(2025, 1, 2), 65)
    n_days = len(dates)
    prices = np.column_stack(
        [
            25_000.0 * (1.0007 ** np.arange(n_days)),
            40_000.0 * (0.9998 ** np.arange(n_days)),
        ]
    )
    budget = 100_000_000.0
    zero_fee_settings = UserSettings(brokerage_fee_rate=Decimal("0"), risk_free_rate=0.04)

    series = simulate_cash_flow_strategy(
        series_id="two_bucket",
        label="Two-Bucket DCA",
        dates=dates,
        symbols=("FPT", "HPG"),
        prices=prices,
        total_budget_vnd=budget,
        funding_schedule=FixedDcaSchedule({"frequency": "monthly", "day_of_month": 1}),
        target_weights=np.array([0.6, 0.4]),
        user_settings=zero_fee_settings,
        lot_mode="board_lot_100",
        cash_yield_mode="risk_free",
    )

    # W_0 == B exactly when day-0 fees are zero
    assert series.total_value_vnd[0] == pytest.approx(budget, rel=1e-12)

    # Every day t: W_t == EquityValue_t + ResidualCash_t + ReserveCash_t
    for t in range(n_days):
        reconstructed = (
            series.invested_equity_vnd[t]
            + series.residual_cash_vnd[t]
            + series.reserve_cash_vnd[t]
        )
        assert series.total_value_vnd[t] == pytest.approx(reconstructed, rel=1e-12)
        assert series.cash_vnd[t] == pytest.approx(
            series.residual_cash_vnd[t] + series.reserve_cash_vnd[t], rel=1e-12
        )
        assert series.residual_cash_vnd[t] >= 0.0
        assert series.reserve_cash_vnd[t] >= 0.0

    # Net profit identity: net_profit_vnd == final_value_vnd - total_budget_vnd
    assert series.metrics.total_budget_vnd == pytest.approx(budget, rel=1e-12)
    assert series.metrics.net_profit_vnd == pytest.approx(
        series.metrics.final_value_vnd - budget, rel=1e-12
    )
    assert series.metrics.net_profit_pct == pytest.approx(
        series.metrics.net_profit_vnd / budget, rel=1e-12
    )


def test_exact_vn_brokerage_fee_sell_tax_and_cost_drag_accounting() -> None:
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.03)
    sell_tax = float(DEFAULT_MARKET_RULES.sell_tax)  # 0.001 (0.1%)
    broker_fee = float(settings.brokerage_fee_rate)  # 0.0015 (0.15%)

    ledger = PortfolioLedger(
        symbols=("FPT", "VNM"),
        user_settings=settings,
        total_budget_vnd=100_000_000.0,
        lot_mode="fractional",
        market_rules=DEFAULT_MARKET_RULES,
    )

    d0 = date(2025, 1, 2)
    prices_d0 = np.array([100_000.0, 50_000.0], dtype=np.float64)
    ledger.transfer_from_reserve(d0, 100_000_000.0)
    buy_trades = ledger.rebalance(d0, prices_d0, np.array([1.0, 0.0]))

    assert len(buy_trades) == 1
    tr_buy = buy_trades[0]
    expected_buy_notional = 100_000_000.0 / (1.0 + broker_fee)
    expected_buy_fee = expected_buy_notional * broker_fee
    assert tr_buy.side == "buy"
    assert tr_buy.notional_vnd == pytest.approx(expected_buy_notional, rel=1e-12)
    assert tr_buy.fee_vnd == pytest.approx(expected_buy_fee, rel=1e-12)
    assert tr_buy.tax_vnd == 0.0
    assert ledger.residual_cash_vnd == pytest.approx(0.0, abs=1e-6)
    assert ledger.reserve_cash_vnd == 0.0
    assert ledger.total_fees_vnd == pytest.approx(expected_buy_fee, rel=1e-12)
    assert ledger.total_tax_vnd == 0.0

    # Day 1: rotate 100% from FPT into VNM -> sell executes BEFORE buy, deducting fee + 0.1% tax.
    d1 = date(2025, 1, 3)
    prices_d1 = np.array([100_000.0, 50_000.0], dtype=np.float64)
    rebal_trades = ledger.rebalance(d1, prices_d1, np.array([0.0, 1.0]))

    assert len(rebal_trades) == 2
    assert rebal_trades[0].side == "sell"
    assert rebal_trades[0].symbol == "FPT"
    assert rebal_trades[1].side == "buy"
    assert rebal_trades[1].symbol == "VNM"

    sell_notional = expected_buy_notional
    expected_sell_fee = sell_notional * broker_fee
    expected_sell_tax = sell_notional * sell_tax
    net_sell_proceeds = sell_notional - expected_sell_fee - expected_sell_tax
    expected_second_buy_notional = net_sell_proceeds / (1.0 + broker_fee)
    expected_second_buy_fee = expected_second_buy_notional * broker_fee

    assert rebal_trades[0].fee_vnd == pytest.approx(expected_sell_fee, rel=1e-12)
    assert rebal_trades[0].tax_vnd == pytest.approx(expected_sell_tax, rel=1e-12)
    assert rebal_trades[1].notional_vnd == pytest.approx(expected_second_buy_notional, rel=1e-12)
    assert rebal_trades[1].fee_vnd == pytest.approx(expected_second_buy_fee, rel=1e-12)
    assert rebal_trades[1].tax_vnd == 0.0

    assert ledger.shares[0] == 0.0
    assert ledger.residual_cash_vnd == pytest.approx(0.0, abs=1e-6)
    assert ledger.total_fees_vnd == pytest.approx(
        expected_buy_fee + expected_sell_fee + expected_second_buy_fee, rel=1e-12
    )
    assert ledger.total_tax_vnd == pytest.approx(expected_sell_tax, rel=1e-12)
    # Exact cash conservation: initial budget == final total value + total fees & tax
    assert ledger.total_value(prices_d1) + ledger.total_fees_and_tax_vnd == pytest.approx(
        100_000_000.0, rel=1e-12
    )


def test_buy_sizing_never_creates_negative_cash_at_exact_lot_boundary() -> None:
    # Cash = 3,000,000 VND, price = 30,000 -> 1 lot notional is 3,000,000,
    # but with 1% fee, total outlay = 3,030,000 > 3,000,000 -> must NOT buy 1 lot!
    settings = UserSettings(brokerage_fee_rate=Decimal("0.01"), risk_free_rate=0.0)
    ledger = PortfolioLedger(
        symbols=("HPG",),
        user_settings=settings,
        total_budget_vnd=3_000_000.0,
        lot_mode="board_lot_100",
    )
    d0 = date(2025, 1, 2)
    ledger.transfer_from_reserve(d0, 3_000_000.0)
    trades = ledger.rebalance(d0, np.array([30_000.0]), np.array([1.0]))

    assert trades == []
    assert ledger.shares[0] == 0.0
    assert ledger.residual_cash_vnd == pytest.approx(3_000_000.0, rel=1e-12)


def test_vn_100_share_lot_rounding_and_cash_carry_forward() -> None:
    # Stock price = 30,000 VND/share -> 1 board lot (100 shares) = 3,000,000 VND + 4,500 fee.
    # Monthly deposit = 2,000,000 VND (< 1 lot!) -> must carry cash forward in residual_cash.
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.0)
    dates = [
        date(2025, 1, 2),
        date(2025, 2, 3),
        date(2025, 3, 3),
    ]
    prices = np.full((3, 1), 30_000.0, dtype=np.float64)

    series = simulate_cash_flow_strategy(
        series_id="lot_carry",
        label="VN Lot Carry",
        dates=dates,
        symbols=("HPG",),
        prices=prices,
        total_budget_vnd=6_000_000.0,
        funding_schedule=FixedDcaSchedule({"frequency": "monthly", "day_of_month": 1}),
        target_weights=np.array([1.0], dtype=np.float64),
        user_settings=settings,
        lot_mode="board_lot_100",
        cash_yield_mode="zero",
        exchanges={"HPG": "HOSE"},
    )

    # Month 1: 2M transferred (< 3.0045M lot cost) -> 0 shares, 2M residual + 4M reserve = 6M total
    assert series.residual_cash_vnd[0] == pytest.approx(2_000_000.0, rel=1e-12)
    assert series.reserve_cash_vnd[0] == pytest.approx(4_000_000.0, rel=1e-12)
    assert series.total_value_vnd[0] == pytest.approx(6_000_000.0, rel=1e-12)

    # Month 2: 2M residual + 2M transferred = 4M -> buys 100 shares (3M + 4,500), 995,500 residual
    assert series.residual_cash_vnd[1] == pytest.approx(995_500.0, rel=1e-12)
    assert series.reserve_cash_vnd[1] == pytest.approx(2_000_000.0, rel=1e-12)

    # Month 3: 995,500 + 2M = 2,995,500 (< 3,004,500) -> still 0 extra lots, reserve == 0
    assert series.residual_cash_vnd[2] == pytest.approx(2_995_500.0, rel=1e-12)
    assert series.reserve_cash_vnd[2] == pytest.approx(0.0, abs=1e-9)
    assert series.metrics.ending_reserve_cash_vnd == pytest.approx(0.0, abs=1e-9)
    assert series.metrics.ending_residual_cash_vnd == pytest.approx(2_995_500.0, rel=1e-12)

    assert series.trade_count == 1
    assert series.trades[0].shares == 100.0
    assert series.metrics.total_fees_and_tax_vnd == pytest.approx(4_500.0, rel=1e-12)
    assert series.metrics.cost_drag_pct == pytest.approx(4_500.0 / 6_000_000.0, rel=1e-12)
    assert all(tr.shares % 100 == 0 for tr in series.trades)


def test_vn_lot_mode_multi_stock_residual_lot_deployment() -> None:
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.0)
    ledger = PortfolioLedger(
        symbols=("AAA", "BBB"),
        user_settings=settings,
        total_budget_vnd=5_000_000.0,
        lot_mode="board_lot_100",
    )
    d0 = date(2025, 1, 2)
    prices = np.array([30_000.0, 30_000.0], dtype=np.float64)
    ledger.transfer_from_reserve(d0, 5_000_000.0)
    trades = ledger.rebalance(d0, prices, np.array([0.5, 0.5]))

    assert len(trades) == 1
    assert trades[0].shares == 100.0
    assert ledger.residual_cash_vnd == pytest.approx(5_000_000.0 - 3_004_500.0, rel=1e-12)
    assert all(int(s) % 100 == 0 for s in ledger.shares)


def test_cash_yield_accrues_on_both_reserve_and_residual_cash() -> None:
    # 11 trading days (10 accrual intervals) at 5.04% risk-free rate (0.0002/day exact).
    # Split 50% into residual_cash (0% equity target) and keep 50% in reserve_cash ->
    # BOTH buckets must compound by (1 + 0.0504/252)^10!
    n_days = 11
    dates = _trading_dates(date(2025, 1, 2), n_days)
    prices = np.full((n_days, 1), 10_000.0, dtype=np.float64)
    settings = UserSettings(brokerage_fee_rate=Decimal("0"), risk_free_rate=0.0504)

    # Single-period fixed_dca with periodic_amount=50M on a 100M budget over 1 month:
    # day 0 transfers 50M to residual_cash, leaves 50M in reserve_cash for all 10 intervals.
    dca_half = FixedDcaSchedule(
        {"frequency": "monthly", "day_of_month": 1, "periodic_amount": 50_000_000.0}
    )

    series_rf = simulate_cash_flow_strategy(
        series_id="yield_rf",
        label="Risk-Free Yield",
        dates=dates,
        symbols=("FPT",),
        prices=prices,
        total_budget_vnd=100_000_000.0,
        funding_schedule=dca_half,
        target_weights=np.array([0.0], dtype=np.float64),
        user_settings=settings,
        cash_yield_mode="risk_free",
        trading_days=252,
    )
    series_zero = simulate_cash_flow_strategy(
        series_id="yield_zero",
        label="Zero Yield",
        dates=dates,
        symbols=("FPT",),
        prices=prices,
        total_budget_vnd=100_000_000.0,
        funding_schedule=FixedDcaSchedule(
            {"frequency": "monthly", "day_of_month": 1, "periodic_amount": 50_000_000.0}
        ),
        target_weights=np.array([0.0], dtype=np.float64),
        user_settings=settings,
        cash_yield_mode="zero",
        trading_days=252,
    )

    factor = (1.0 + 0.0504 / 252.0) ** 10
    assert series_rf.metrics.ending_reserve_cash_vnd == pytest.approx(50_000_000.0 * factor)
    assert series_rf.metrics.ending_residual_cash_vnd == pytest.approx(50_000_000.0 * factor)
    assert series_rf.metrics.final_value_vnd == pytest.approx(100_000_000.0 * factor)

    assert series_zero.metrics.ending_reserve_cash_vnd == pytest.approx(50_000_000.0)
    assert series_zero.metrics.ending_residual_cash_vnd == pytest.approx(50_000_000.0)
    assert series_zero.metrics.final_value_vnd == pytest.approx(100_000_000.0)


def test_contribute_only_mode_allocates_to_underweight_with_zero_sells() -> None:
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.0)
    ledger = PortfolioLedger(
        symbols=("WIN", "LAG"),
        user_settings=settings,
        total_budget_vnd=120_000_000.0,
        lot_mode="fractional",
    )

    d0 = date(2025, 1, 2)
    ledger.transfer_from_reserve(d0, 100_000_000.0)
    ledger.rebalance(d0, np.array([10_000.0, 10_000.0]), np.array([0.5, 0.5]), contribute_only=True)
    shares_win_before = float(ledger.shares[0])
    shares_lag_before = float(ledger.shares[1])

    d1 = date(2025, 2, 3)
    ledger.transfer_from_reserve(d1, 20_000_000.0)
    trades = ledger.rebalance(
        d1,
        np.array([30_000.0, 10_000.0]),
        np.array([0.5, 0.5]),
        contribute_only=True,
    )

    assert all(tr.side == "buy" for tr in trades)
    assert len(trades) == 1
    assert trades[0].symbol == "LAG"
    assert float(ledger.shares[0]) == pytest.approx(shares_win_before, rel=1e-12)
    assert float(ledger.shares[1]) > shares_lag_before
    assert ledger.total_tax_vnd == 0.0


def test_missing_nan_price_skips_untradable_asset_and_validates_inputs() -> None:
    dates = _trading_dates(date(2025, 1, 2), 5)
    prices = np.array(
        [
            [10_000.0, 20_000.0],
            [10_500.0, np.nan],
            [11_000.0, 20_500.0],
            [11_200.0, 21_000.0],
            [11_500.0, 21_500.0],
        ],
        dtype=np.float64,
    )
    settings = UserSettings(brokerage_fee_rate=Decimal("0.0015"), risk_free_rate=0.03)
    series = simulate_cash_flow_strategy(
        series_id="nan_test",
        label="NaN Safe",
        dates=dates,
        symbols=("AAA", "BBB"),
        prices=prices,
        total_budget_vnd=50_000_000.0,
        funding_schedule=LumpSumSchedule(),
        target_weights=np.array([0.5, 0.5]),
        user_settings=settings,
        rebalance_days={1, 2},
    )
    assert all(np.isfinite(series.total_value_vnd))
    assert not any(tr.date == dates[1] and tr.symbol == "BBB" for tr in series.trades)

    with pytest.raises(StrategyLabError):
        simulate_cash_flow_strategy(
            series_id="bad",
            label="Bad",
            dates=dates,
            symbols=("AAA",),
            prices=prices,
            total_budget_vnd=10_000_000.0,
            funding_schedule=LumpSumSchedule(),
            target_weights=np.array([1.0]),
            user_settings=settings,
        )
