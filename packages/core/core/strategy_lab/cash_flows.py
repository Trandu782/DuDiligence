"""Two-bucket cash-flow portfolio ledger and daily simulation engine.

Models realistic Vietnamese equity execution on aligned daily ``adj_close``
price matrices with strict total-budget parity:

* **Two-bucket conservation**: every strategy starts with total wealth
  ``W_0 = total_budget_vnd`` in ``reserve_cash_vnd``. On every trading day ``t``:
  ``W_t = EquityValue_t + ResidualCash_t + ReserveCash_t``.
* **Cash yield**: ``cash_yield_mode="risk_free"`` accrues daily
  (``UserSettings.risk_free_rate / trading_days``) on both ``reserve_cash_vnd``
  and ``residual_cash_vnd``; ``cash_yield_mode="zero"`` accrues ``0.0``.
* **VN board lots**: ``lot_mode="board_lot_100"`` floors buy/sell quantities to
  multiples of ``DEFAULT_MARKET_RULES.exchanges[exchange].lot_size`` (100),
  executes sells before buys, never oversells, never creates negative cash, and
  carries unspent cash forward in ``residual_cash_vnd``.
* **VN transaction costs**: deducts ``UserSettings.brokerage_fee_rate`` on both
  buys and sells plus ``DEFAULT_MARKET_RULES.sell_tax`` (0.10%) on sells only.
* **Metrics**: XIRR and TWR are computed on the deployed portfolio
  ``P_t = EquityValue_t + ResidualCash_t`` stripped of external transfers,
  with Sharpe matching ``core.backtest._sim.py`` and
  ``cost_drag_pct = total_fees_and_tax_vnd / total_budget_vnd``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import date

import numpy as np

from core.market_rules import DEFAULT_MARKET_RULES, MarketRules
from core.settings import UserSettings
from core.strategy_lab.interfaces import (
    DEFAULT_LOT_SIZE,
    DEFAULT_TRADING_DAYS,
    CashFlowEvent,
    CashYieldMode,
    FundingContext,
    FundingSchedule,
    LotMode,
    Matrix,
    StrategyLabError,
    StrategyLabMetrics,
    StrategySeries,
    TradeEvent,
    Vector,
    WeightSnapshot,
)
from core.strategy_lab.metrics import compute_twr_series, compute_xirr

_CASH_EPS = 1e-9
_SHARE_EPS = 1e-12
_WEIGHT_EPS = 1e-9
_DUST_WEIGHT = 1e-6


def _resolve_lot_sizes(
    symbols: Sequence[str],
    market_rules: MarketRules,
    exchanges: Mapping[str, str] | None = None,
    lot_size_override: int | None = None,
) -> tuple[int, ...]:
    """Resolve per-symbol board-lot sizes from ``market_rules.exchanges``."""
    if lot_size_override is not None:
        if lot_size_override <= 0:
            raise StrategyLabError(f"lot_size must be positive; got {lot_size_override}.")
        return tuple(lot_size_override for _ in symbols)

    default_size = (
        market_rules.exchanges["HOSE"].lot_size
        if "HOSE" in market_rules.exchanges
        else (
            next(iter(market_rules.exchanges.values())).lot_size
            if market_rules.exchanges
            else DEFAULT_LOT_SIZE
        )
    )
    if not exchanges:
        return tuple(default_size for _ in symbols)

    resolved: list[int] = []
    for sym in symbols:
        ex_code = exchanges.get(sym, "HOSE")
        rule = market_rules.exchanges.get(ex_code)
        resolved.append(rule.lot_size if rule is not None else default_size)
    return tuple(resolved)


def _weights_snapshot_dict(symbols: Sequence[str], vector: Vector) -> dict[str, float]:
    """Convert a weight vector into a clean ``{symbol: weight}`` mapping."""
    result: dict[str, float] = {}
    for idx, symbol in enumerate(symbols):
        val = float(vector[idx])
        result[symbol] = 0.0 if abs(val) < _DUST_WEIGHT or val <= 0.0 else val
    return result


def _compute_average_weights(
    symbols: Sequence[str],
    snapshots: Sequence[WeightSnapshot],
) -> dict[str, float]:
    """Compute the simple mean target weight across ``snapshots`` per symbol."""
    if not snapshots:
        return {}
    count = float(len(snapshots))
    return {
        sym: sum(float(snap.weights.get(sym, 0.0)) for snap in snapshots) / count
        for sym in symbols
    }


def _validate_target_weights(raw: Vector, n_assets: int) -> Vector:
    """Validate and copy a target weight vector (long-only, finite, sum <= 1)."""
    weights = np.asarray(raw, dtype=np.float64).copy()
    if weights.ndim != 1 or weights.shape[0] != n_assets:
        raise StrategyLabError(
            f"Target weights shape must be ({n_assets},); got {weights.shape}."
        )
    if not bool(np.isfinite(weights).all()):
        raise StrategyLabError("Target weights must contain only finite numbers.")
    if bool((weights < -_WEIGHT_EPS).any()):
        raise StrategyLabError("Target weights must be non-negative (long-only).")
    weights = np.where(weights < 0.0, 0.0, weights)
    total = float(np.sum(weights))
    if total > 1.0 + 1e-6:
        raise StrategyLabError(
            f"Target weights sum ({total:.6f}) must not exceed 1.0."
        )
    if total > 1.0:
        weights /= total
    return weights


class PortfolioLedger:
    """Mutable two-bucket cash, share, fee, and sell-tax accounting ledger.

    Tracks:
    * ``reserve_cash_vnd``: undeployed budget waiting to be transferred in.
    * ``residual_cash_vnd``: uninvested cash inside the deployed portfolio
      (e.g. from 100-share lot rounding or cash-overlay exits).
    * ``shares``: held share counts per symbol (multiples of ``lot_size`` in
      ``board_lot_100`` mode).
    """

    def __init__(
        self,
        *,
        symbols: Sequence[str],
        user_settings: UserSettings,
        total_budget_vnd: float = 0.0,
        lot_mode: LotMode = "fractional",
        cash_yield_mode: CashYieldMode = "zero",
        market_rules: MarketRules = DEFAULT_MARKET_RULES,
        exchanges: Mapping[str, str] | None = None,
        lot_size: int | None = None,
        trading_days: int = DEFAULT_TRADING_DAYS,
    ) -> None:
        if not symbols:
            raise StrategyLabError("PortfolioLedger requires at least one symbol.")
        if total_budget_vnd < 0.0 or not math.isfinite(total_budget_vnd):
            raise StrategyLabError(
                f"total_budget_vnd must be a non-negative finite number; got {total_budget_vnd}."
            )
        if trading_days <= 0:
            raise StrategyLabError(f"trading_days must be positive; got {trading_days}.")

        self.symbols: tuple[str, ...] = tuple(s.strip().upper() for s in symbols)
        self.lot_mode: LotMode = lot_mode
        self.lot_sizes: tuple[int, ...] = _resolve_lot_sizes(
            self.symbols, market_rules, exchanges=exchanges, lot_size_override=lot_size
        )
        self.lot_size: int = self.lot_sizes[0]
        self.broker_fee_rate: float = float(user_settings.brokerage_fee_rate)
        self.sell_tax_rate: float = float(market_rules.sell_tax)
        self.cash_yield_mode: CashYieldMode = cash_yield_mode
        self.cash_yield_rate: float = (
            float(user_settings.risk_free_rate) if cash_yield_mode == "risk_free" else 0.0
        )
        self.trading_days: int = trading_days

        self.total_budget_vnd: float = float(total_budget_vnd)
        self.reserve_cash_vnd: float = float(total_budget_vnd)
        self.residual_cash_vnd: float = 0.0
        self.shares: Vector = np.zeros(len(self.symbols), dtype=np.float64)
        self.total_invested_vnd: float = 0.0
        self.total_withdrawn_vnd: float = 0.0
        self.total_fees_vnd: float = 0.0
        self.total_tax_vnd: float = 0.0
        self.total_one_way_notional: float = 0.0

        self.cash_flows: list[CashFlowEvent] = []
        self.trades: list[TradeEvent] = []

    @property
    def total_cash_vnd(self) -> float:
        """Return combined uninvested cash (``residual_cash_vnd + reserve_cash_vnd``)."""
        return self.residual_cash_vnd + self.reserve_cash_vnd

    @property
    def total_fees_and_tax_vnd(self) -> float:
        """Return exact sum of brokerage fees and sell taxes paid in VND."""
        return self.total_fees_vnd + self.total_tax_vnd

    def holdings_values(self, prices: Vector) -> Vector:
        """Return per-symbol mark-to-market values using finite positive ``prices``."""
        valid = np.isfinite(prices) & (prices > 0.0)
        safe_prices = np.where(valid, prices, 0.0)
        return np.asarray(self.shares * safe_prices, dtype=np.float64)

    def equity_value(self, prices: Vector) -> float:
        """Return total invested equity mark-to-market value in VND."""
        return float(np.sum(self.holdings_values(prices)))

    def deployed_value(self, prices: Vector) -> float:
        """Return deployed portfolio value ``P_t = EquityValue_t + ResidualCash_t``."""
        return self.equity_value(prices) + self.residual_cash_vnd

    def total_value(self, prices: Vector) -> float:
        """Return total wealth ``W_t = EquityValue_t + ResidualCash_t + ReserveCash_t``."""
        return self.equity_value(prices) + self.residual_cash_vnd + self.reserve_cash_vnd

    def current_weights(self, prices: Vector) -> Vector:
        """Return current equity weight vector relative to deployed portfolio value."""
        deployed = self.deployed_value(prices)
        if deployed <= _CASH_EPS:
            return np.zeros(len(self.symbols), dtype=np.float64)
        return np.asarray(self.holdings_values(prices) / deployed, dtype=np.float64)

    def accrue_cash_yield(self) -> tuple[float, float]:
        """Accrue one trading day of yield on both ``reserve_cash_vnd`` and ``residual_cash_vnd``.

        Returns:
            ``(reserve_interest_vnd, residual_interest_vnd)``.
        """
        if self.cash_yield_rate <= 0.0:
            return 0.0, 0.0
        daily_rate = self.cash_yield_rate / float(self.trading_days)
        reserve_interest = (
            self.reserve_cash_vnd * daily_rate if self.reserve_cash_vnd > _CASH_EPS else 0.0
        )
        residual_interest = (
            self.residual_cash_vnd * daily_rate if self.residual_cash_vnd > _CASH_EPS else 0.0
        )
        self.reserve_cash_vnd += reserve_interest
        self.residual_cash_vnd += residual_interest
        return reserve_interest, residual_interest

    def transfer_from_reserve(
        self,
        current_date: date,
        amount_vnd: float,
        *,
        kind: str = "deposit",
        note: str = "",
    ) -> float:
        """Transfer up to ``amount_vnd`` from ``reserve_cash_vnd`` to ``residual_cash_vnd``.

        Total wealth ``W_t`` is strictly invariant across this transfer.
        """
        if amount_vnd <= _CASH_EPS or self.reserve_cash_vnd <= _CASH_EPS:
            return 0.0
        transfer = min(float(amount_vnd), self.reserve_cash_vnd)
        self.reserve_cash_vnd = max(0.0, self.reserve_cash_vnd - transfer)
        self.residual_cash_vnd += transfer
        self.total_invested_vnd += transfer
        self.cash_flows.append(
            CashFlowEvent(date=current_date, amount_vnd=transfer, kind=kind, note=note)
        )
        return transfer

    def deposit(
        self,
        current_date: date,
        amount_vnd: float,
        *,
        kind: str = "deposit",
        note: str = "",
    ) -> float:
        """Deposit external cash directly into ``residual_cash_vnd`` (standalone ledger use)."""
        if amount_vnd <= _CASH_EPS:
            return 0.0
        self.residual_cash_vnd += float(amount_vnd)
        self.total_invested_vnd += float(amount_vnd)
        self.total_budget_vnd += float(amount_vnd)
        self.cash_flows.append(
            CashFlowEvent(date=current_date, amount_vnd=float(amount_vnd), kind=kind, note=note)
        )
        return float(amount_vnd)

    def withdraw_to_reserve(
        self,
        current_date: date,
        amount_vnd: float,
        prices: Vector,
        *,
        kind: str = "withdrawal",
        note: str = "",
    ) -> float:
        """Withdraw up to ``amount_vnd`` from deployed portfolio back to ``reserve_cash_vnd``."""
        if amount_vnd <= _CASH_EPS:
            return 0.0

        day_sell_notional = 0.0
        if self.residual_cash_vnd < amount_vnd - _CASH_EPS:
            shortfall = amount_vnd - self.residual_cash_vnd
            tradable = np.isfinite(prices) & (prices > 0.0) & (self.shares > _SHARE_EPS)
            tradable_values = np.where(tradable, self.shares * prices, 0.0)
            total_tradable = float(np.sum(tradable_values))
            net_factor = 1.0 - self.broker_fee_rate - self.sell_tax_rate
            if total_tradable > _CASH_EPS and net_factor > 0.0:
                gross_needed = min(total_tradable, shortfall / net_factor)
                fraction = gross_needed / total_tradable
                for idx in range(len(self.symbols)):
                    if not bool(tradable[idx]):
                        continue
                    price = float(prices[idx])
                    raw_shares = float(self.shares[idx]) * fraction
                    sell_shares = self._round_sell_shares(
                        idx, raw_shares, float(self.shares[idx])
                    )
                    if sell_shares > _SHARE_EPS:
                        day_sell_notional += self._execute_sell(
                            current_date, idx, sell_shares, price
                        )

        if day_sell_notional > 0.0:
            self.total_one_way_notional += 0.5 * day_sell_notional

        actual = min(float(amount_vnd), self.residual_cash_vnd)
        if actual <= _CASH_EPS:
            return 0.0

        self.residual_cash_vnd = max(0.0, self.residual_cash_vnd - actual)
        self.reserve_cash_vnd += actual
        self.total_withdrawn_vnd += actual
        self.cash_flows.append(
            CashFlowEvent(date=current_date, amount_vnd=-actual, kind=kind, note=note)
        )
        return actual

    def rebalance(
        self,
        current_date: date,
        prices: Vector,
        target_weights: Vector,
        *,
        contribute_only: bool = False,
        valuation_prices: Vector | None = None,
    ) -> list[TradeEvent]:
        """Trade the deployed portfolio toward ``target_weights``.

        Executes sells strictly before buys (unless ``contribute_only=True``,
        which executes zero sells and allocates ``residual_cash_vnd`` solely to
        underweight holdings). Never creates negative cash or oversells shares.
        """
        targets = _validate_target_weights(target_weights, len(self.symbols))
        mark_prices = prices if valuation_prices is None else valuation_prices
        tradable = np.isfinite(prices) & (prices > 0.0)

        start_trade_idx = len(self.trades)
        day_sell_notional = 0.0
        day_buy_notional = 0.0

        deployed_before = self.deployed_value(mark_prices)
        if deployed_before <= _CASH_EPS:
            return []

        # Phase 1: Execute sells before buys (skipped in contribute_only mode).
        if not contribute_only:
            holdings_before = self.holdings_values(mark_prices)
            target_values_before = targets * deployed_before
            for idx in range(len(self.symbols)):
                if not bool(tradable[idx]) or self.shares[idx] <= _SHARE_EPS:
                    continue
                excess_value = float(holdings_before[idx] - target_values_before[idx])
                if excess_value <= _CASH_EPS:
                    continue
                price = float(prices[idx])
                if float(targets[idx]) <= _WEIGHT_EPS:
                    raw_sell = float(self.shares[idx])
                else:
                    raw_sell = min(float(self.shares[idx]), excess_value / price)
                sell_shares = self._round_sell_shares(idx, raw_sell, float(self.shares[idx]))
                if sell_shares > _SHARE_EPS:
                    day_sell_notional += self._execute_sell(current_date, idx, sell_shares, price)

        # Phase 2: Execute buys funded strictly from residual_cash_vnd.
        deployed_after_sells = self.deployed_value(mark_prices)
        target_cash_weight = max(0.0, 1.0 - float(np.sum(targets)))
        reserved_target_cash = target_cash_weight * deployed_after_sells
        spendable_cash = max(0.0, self.residual_cash_vnd - reserved_target_cash)

        if spendable_cash > _CASH_EPS:
            holdings_after_sells = self.holdings_values(mark_prices)
            target_values = targets * deployed_after_sells
            gaps = np.where(
                tradable,
                np.maximum(0.0, target_values - holdings_after_sells),
                0.0,
            )
            total_gap = float(np.sum(gaps))

            if total_gap > _CASH_EPS:
                buy_multiplier = 1.0 + self.broker_fee_rate
                max_notional = spendable_cash / buy_multiplier
                scale = min(1.0, max_notional / total_gap)
                desired_notionals = gaps * scale

                for idx in range(len(self.symbols)):
                    budget_notional = float(desired_notionals[idx])
                    if budget_notional <= _CASH_EPS or not bool(tradable[idx]):
                        continue
                    price = float(prices[idx])
                    live_spendable = max(0.0, self.residual_cash_vnd - reserved_target_cash)
                    max_affordable_notional = live_spendable / buy_multiplier
                    effective_notional = min(budget_notional, max_affordable_notional)
                    buy_shares = self._round_buy_shares(idx, effective_notional / price)
                    if buy_shares > _SHARE_EPS:
                        day_buy_notional += self._execute_buy(current_date, idx, buy_shares, price)

                if self.lot_mode == "board_lot_100":
                    day_buy_notional += self._deploy_residual_lots(
                        current_date=current_date,
                        prices=prices,
                        tradable=tradable,
                        target_values=target_values,
                        reserved_target_cash=reserved_target_cash,
                    )

        if day_sell_notional > 0.0 or day_buy_notional > 0.0:
            self.total_one_way_notional += 0.5 * (day_sell_notional + day_buy_notional)

        return self.trades[start_trade_idx:]

    def _round_sell_shares(self, asset_idx: int, raw_shares: float, held_shares: float) -> float:
        """Round sell quantity down to whole lots in VN lot mode, never exceeding holdings."""
        clamped = min(max(0.0, raw_shares), max(0.0, held_shares))
        if self.lot_mode == "board_lot_100":
            lot = self.lot_sizes[asset_idx]
            lots = math.floor((clamped + _SHARE_EPS) / float(lot))
            return float(lots * lot)
        return clamped

    def _round_buy_shares(self, asset_idx: int, raw_shares: float) -> float:
        """Round buy quantity down to whole lots in VN lot mode."""
        if raw_shares <= _SHARE_EPS:
            return 0.0
        if self.lot_mode == "board_lot_100":
            lot = self.lot_sizes[asset_idx]
            lots = math.floor((raw_shares + _SHARE_EPS) / float(lot))
            return float(lots * lot)
        return raw_shares

    def _execute_sell(
        self,
        current_date: date,
        asset_idx: int,
        shares: float,
        price: float,
    ) -> float:
        """Execute a sell order, deducting brokerage fee and VN sell tax."""
        notional = shares * price
        fee = notional * self.broker_fee_rate
        tax = notional * self.sell_tax_rate

        remaining_shares = float(self.shares[asset_idx]) - shares
        self.shares[asset_idx] = 0.0 if remaining_shares <= _SHARE_EPS else remaining_shares
        self.residual_cash_vnd += notional - fee - tax
        self.total_fees_vnd += fee
        self.total_tax_vnd += tax

        self.trades.append(
            TradeEvent(
                date=current_date,
                symbol=self.symbols[asset_idx],
                side="sell",
                shares=shares,
                price=price,
                notional_vnd=notional,
                fee_vnd=fee,
                tax_vnd=tax,
            )
        )
        return notional

    def _execute_buy(
        self,
        current_date: date,
        asset_idx: int,
        shares: float,
        price: float,
    ) -> float:
        """Execute a buy order, ensuring ``notional * (1 + broker_fee_rate) <= cash``."""
        notional = shares * price
        fee = notional * self.broker_fee_rate
        total_outlay = notional + fee

        if total_outlay > self.residual_cash_vnd + _CASH_EPS:
            if self.lot_mode == "board_lot_100":
                lot = self.lot_sizes[asset_idx]
                lot_cost = float(lot) * price * (1.0 + self.broker_fee_rate)
                affordable_lots = math.floor((self.residual_cash_vnd + _CASH_EPS) / lot_cost)
                shares = float(max(0, affordable_lots) * lot)
            else:
                shares = max(
                    0.0, self.residual_cash_vnd / (price * (1.0 + self.broker_fee_rate))
                )
            if shares <= _SHARE_EPS:
                return 0.0
            notional = shares * price
            fee = notional * self.broker_fee_rate
            total_outlay = notional + fee

        self.shares[asset_idx] += shares
        self.residual_cash_vnd = max(0.0, self.residual_cash_vnd - total_outlay)
        self.total_fees_vnd += fee

        self.trades.append(
            TradeEvent(
                date=current_date,
                symbol=self.symbols[asset_idx],
                side="buy",
                shares=shares,
                price=price,
                notional_vnd=notional,
                fee_vnd=fee,
                tax_vnd=0.0,
            )
        )
        return notional

    def _deploy_residual_lots(
        self,
        *,
        current_date: date,
        prices: Vector,
        tradable: np.ndarray,
        target_values: Vector,
        reserved_target_cash: float,
    ) -> float:
        """Greedily buy single board lots while an underweight asset strictly benefits."""
        buy_multiplier = 1.0 + self.broker_fee_rate
        extra_notional = 0.0

        while True:
            spendable = max(0.0, self.residual_cash_vnd - reserved_target_cash)
            if spendable <= _CASH_EPS:
                break

            best_idx = -1
            best_gap = 0.0
            for idx in range(len(self.symbols)):
                if not bool(tradable[idx]):
                    continue
                price = float(prices[idx])
                lot = self.lot_sizes[idx]
                lot_notional = float(lot) * price
                lot_cost = lot_notional * buy_multiplier
                if lot_cost > spendable + _CASH_EPS:
                    continue
                current_val = float(self.shares[idx]) * price
                gap = float(target_values[idx]) - current_val
                if gap > 0.5 * lot_notional and gap > best_gap:
                    best_gap = gap
                    best_idx = idx

            if best_idx < 0:
                break

            lot_shares = float(self.lot_sizes[best_idx])
            notional = self._execute_buy(
                current_date, best_idx, lot_shares, float(prices[best_idx])
            )
            if notional <= _CASH_EPS:
                break
            extra_notional += notional

        return extra_notional


def _resolve_target_weights(
    target_weights: Vector | Matrix | Callable[[int, date, Vector], Vector],
    day_index: int,
    current_date: date,
    current_weights: Vector,
) -> Vector:
    """Resolve static vector, daily matrix, or dynamic callback into day ``day_index`` weights."""
    if callable(target_weights):
        return target_weights(day_index, current_date, current_weights)
    arr = np.asarray(target_weights, dtype=np.float64)
    if arr.ndim == 1:
        return arr
    if arr.ndim == 2:
        return np.asarray(arr[day_index], dtype=np.float64)
    raise StrategyLabError(
        f"target_weights must be 1D, 2D, or callable; got {arr.ndim}D array."
    )


def simulate_cash_flow_strategy(
    *,
    series_id: str,
    label: str,
    dates: Sequence[date],
    symbols: Sequence[str],
    prices: Matrix,
    total_budget_vnd: float,
    funding_schedule: FundingSchedule,
    target_weights: Vector | Matrix | Callable[[int, date, Vector], Vector],
    user_settings: UserSettings,
    lot_mode: LotMode = "fractional",
    cash_yield_mode: CashYieldMode = "zero",
    rebalance_days: Collection[int] | None = None,
    benchmark_prices: Vector | None = None,
    market_rules: MarketRules = DEFAULT_MARKET_RULES,
    exchanges: Mapping[str, str] | None = None,
    lot_size: int | None = None,
    trading_days: int = DEFAULT_TRADING_DAYS,
    contribute_only_override: bool | None = None,
    trade_resolver: (
        Callable[[int, date, Vector, float, float, bool], tuple[bool, Vector | None, bool]] | None
    ) = None,
    check_time_budget: Callable[[], None] | None = None,
    warnings: Sequence[str] = (),
) -> StrategySeries:
    """Simulate a daily two-bucket cash-flow strategy over aligned ``adj_close`` prices.

    Args:
        series_id: Stable identifier for the returned :class:`StrategySeries`.
        label: Human-readable display label.
        dates: Sorted trading dates of length ``T``.
        symbols: Ticker symbols of length ``N``.
        prices: Daily ``adj_close`` price levels of shape ``(T, N)``.
        total_budget_vnd: Total VND budget ``B`` starting in ``reserve_cash`` on day 0.
        funding_schedule: Axis 1 funding schedule governing transfers from reserve.
        target_weights: Static weight vector ``(N,)``, precomputed weight matrix
            ``(T, N)``, or callback ``(day_index, current_date, current_weights) -> (N,)``.
        user_settings: User-controlled brokerage fee rate and risk-free rate.
        lot_mode: ``"fractional"`` or ``"board_lot_100"`` (VN 100-share lots).
        cash_yield_mode: ``"zero"`` (0%) or ``"risk_free"`` (accrues
            ``user_settings.risk_free_rate / trading_days`` daily on both
            ``reserve_cash`` and ``residual_cash``).
        rebalance_days: Optional collection of day indices on which to rebalance
            even without a scheduled cash flow.
        benchmark_prices: Optional aligned benchmark price series of shape ``(T,)``
            used for drawdown-triggered schedules (e.g. ``dip_boosted_dca``).
        market_rules: Vietnamese exchange market rules (sell tax and lot sizes).
        exchanges: Optional mapping of ``{symbol: exchange_code}`` for lot-size lookup.
        lot_size: Optional explicit lot size override.
        trading_days: Trading days per year for annualization (default 252).
        contribute_only_override: Optional override forcing contribute-only mode
            on or off regardless of the funding schedule flag.

    Returns:
        Immutable :class:`StrategySeries` with daily two-bucket VND curves,
        deployed-portfolio TWR curves, drawdown, weight snapshots, trades,
        cash flows, and canonical :class:`StrategyLabMetrics`.
    """
    clean_dates = tuple(dates)
    clean_symbols = tuple(s.strip().upper() for s in symbols)
    n_days = len(clean_dates)
    n_assets = len(clean_symbols)

    if n_days == 0:
        raise StrategyLabError("Provide at least one trading date to simulate.")
    if n_assets == 0:
        raise StrategyLabError("Provide at least one symbol to simulate.")
    if not math.isfinite(total_budget_vnd) or total_budget_vnd <= 0.0:
        raise StrategyLabError(
            f"total_budget_vnd must be a positive finite number; got {total_budget_vnd}."
        )

    price_matrix = np.asarray(prices, dtype=np.float64)
    if price_matrix.ndim != 2 or price_matrix.shape != (n_days, n_assets):
        raise StrategyLabError(
            f"prices shape must be ({n_days}, {n_assets}); got {price_matrix.shape}."
        )

    bench_arr: Vector | None = None
    if benchmark_prices is not None:
        bench_arr = np.asarray(benchmark_prices, dtype=np.float64)
        if bench_arr.ndim != 1 or bench_arr.shape[0] != n_days:
            raise StrategyLabError(
                f"benchmark_prices shape must be ({n_days},); got {bench_arr.shape}."
            )

    if not callable(target_weights):
        tw_arr = np.asarray(target_weights, dtype=np.float64)
        if tw_arr.ndim == 2 and tw_arr.shape != (n_days, n_assets):
            raise StrategyLabError(
                f"2D target_weights shape must be ({n_days}, {n_assets}); got {tw_arr.shape}."
            )
        if tw_arr.ndim == 1 and tw_arr.shape[0] != n_assets:
            raise StrategyLabError(
                f"1D target_weights length must be {n_assets}; got {tw_arr.shape[0]}."
            )

    rebalance_set = set(rebalance_days) if rebalance_days is not None else set()

    ledger = PortfolioLedger(
        symbols=clean_symbols,
        user_settings=user_settings,
        total_budget_vnd=float(total_budget_vnd),
        lot_mode=lot_mode,
        cash_yield_mode=cash_yield_mode,
        market_rules=market_rules,
        exchanges=exchanges,
        lot_size=lot_size,
        trading_days=trading_days,
    )
    funding_schedule.prepare(clean_dates, float(total_budget_vnd))

    pre_deployed_curve = np.zeros(n_days, dtype=np.float64)
    post_deployed_curve = np.zeros(n_days, dtype=np.float64)
    total_value_curve = np.zeros(n_days, dtype=np.float64)
    equity_curve = np.zeros(n_days, dtype=np.float64)
    residual_cash_curve = np.zeros(n_days, dtype=np.float64)
    reserve_cash_curve = np.zeros(n_days, dtype=np.float64)
    total_cash_curve = np.zeros(n_days, dtype=np.float64)
    contributed_curve = np.zeros(n_days, dtype=np.float64)
    daily_transfers = np.zeros(n_days, dtype=np.float64)
    weight_snapshots: list[WeightSnapshot] = []

    last_valid_prices = np.zeros(n_assets, dtype=np.float64)

    # Causal (zero look-ahead) TWR NAV on deployed portfolio & benchmark peak for drawdowns.
    running_twr_nav = 1.0
    running_twr_peak = 1.0
    prev_deployed_val = 0.0
    bench_peak = 0.0

    for t in range(n_days):
        if check_time_budget is not None:
            check_time_budget()
        current_date = clean_dates[t]
        day_prices = price_matrix[t]
        valid_today = np.isfinite(day_prices) & (day_prices > 0.0)
        last_valid_prices = np.where(valid_today, day_prices, last_valid_prices)
        valuation_prices = np.where(valid_today, day_prices, last_valid_prices)

        # Overnight cash yield accrues on both reserve_cash and residual_cash before day t flows.
        if t > 0:
            ledger.accrue_cash_yield()

        pre_deployed_val = ledger.deployed_value(valuation_prices)
        pre_deployed_curve[t] = pre_deployed_val

        if t > 0 and prev_deployed_val > _CASH_EPS:
            market_factor = pre_deployed_val / prev_deployed_val
            if math.isfinite(market_factor) and market_factor >= 0.0:
                running_twr_nav *= market_factor
                running_twr_peak = max(running_twr_peak, running_twr_nav)
        portfolio_dd = (
            running_twr_nav / running_twr_peak - 1.0 if running_twr_peak > 0.0 else 0.0
        )

        benchmark_dd: float | None = None
        if bench_arr is not None:
            b_price = float(bench_arr[t])
            if math.isfinite(b_price) and b_price > 0.0:
                bench_peak = max(bench_peak, b_price)
                benchmark_dd = b_price / bench_peak - 1.0 if bench_peak > 0.0 else 0.0

        funding_ctx = FundingContext(
            day_index=t,
            current_date=current_date,
            dates=clean_dates,
            total_budget=float(total_budget_vnd),
            reserve_cash=ledger.reserve_cash_vnd,
            portfolio_value=pre_deployed_val,
            portfolio_drawdown=portfolio_dd,
            benchmark_drawdown=benchmark_dd,
        )
        decision = funding_schedule.decide(funding_ctx)

        actual_cf = 0.0
        if decision.cash_flow_vnd > _CASH_EPS:
            actual_cf = ledger.transfer_from_reserve(
                current_date,
                decision.cash_flow_vnd,
                kind=decision.kind,
                note=decision.note,
            )
        elif decision.cash_flow_vnd < -_CASH_EPS:
            withdrawn = ledger.withdraw_to_reserve(
                current_date,
                -decision.cash_flow_vnd,
                day_prices,
                kind=decision.kind or "withdrawal",
                note=decision.note,
            )
            actual_cf = -withdrawn

        daily_transfers[t] = actual_cf

        if trade_resolver is not None:
            curr_w = ledger.current_weights(valuation_prices)
            deployed_now = ledger.deployed_value(valuation_prices)
            funding_contrib_only = (
                decision.contribute_only or funding_schedule.contribute_only
            )
            should_trade, resolved_targets, effective_contribute_only = trade_resolver(
                t,
                current_date,
                curr_w,
                deployed_now,
                actual_cf,
                funding_contrib_only,
            )
            if should_trade and resolved_targets is not None:
                valid_targets = _validate_target_weights(resolved_targets, n_assets)
                if contribute_only_override is not None:
                    effective_contribute_only = contribute_only_override
                ledger.rebalance(
                    current_date,
                    day_prices,
                    valid_targets,
                    contribute_only=effective_contribute_only,
                    valuation_prices=valuation_prices,
                )
                weight_snapshots.append(
                    WeightSnapshot(
                        date=current_date,
                        weights=_weights_snapshot_dict(clean_symbols, valid_targets),
                    )
                )
        else:
            should_trade = (
                actual_cf > _CASH_EPS
                or decision.trigger_rebalance
                or (t in rebalance_set)
            )
            if should_trade:
                curr_w = ledger.current_weights(valuation_prices)
                raw_targets = _resolve_target_weights(target_weights, t, current_date, curr_w)
                valid_targets = _validate_target_weights(raw_targets, n_assets)

                if contribute_only_override is not None:
                    effective_contribute_only = contribute_only_override
                else:
                    effective_contribute_only = (
                        decision.contribute_only or funding_schedule.contribute_only
                    )

                ledger.rebalance(
                    current_date,
                    day_prices,
                    valid_targets,
                    contribute_only=effective_contribute_only,
                    valuation_prices=valuation_prices,
                )
                weight_snapshots.append(
                    WeightSnapshot(
                        date=current_date,
                        weights=_weights_snapshot_dict(clean_symbols, valid_targets),
                    )
                )

        eq_val = ledger.equity_value(valuation_prices)
        res_cash = ledger.residual_cash_vnd
        rsv_cash = ledger.reserve_cash_vnd
        post_deployed = eq_val + res_cash
        total_val = post_deployed + rsv_cash

        equity_curve[t] = eq_val
        residual_cash_curve[t] = res_cash
        reserve_cash_curve[t] = rsv_cash
        total_cash_curve[t] = res_cash + rsv_cash
        post_deployed_curve[t] = post_deployed
        total_value_curve[t] = total_val
        contributed_curve[t] = ledger.total_invested_vnd

        # Incorporate day t's post-transfer transaction cost into causal TWR NAV.
        post_transfer_capital = pre_deployed_val + actual_cf
        if post_transfer_capital > _CASH_EPS:
            cost_factor = post_deployed / post_transfer_capital
            if math.isfinite(cost_factor) and cost_factor >= 0.0:
                running_twr_nav *= cost_factor
                running_twr_peak = max(running_twr_peak, running_twr_nav)
        prev_deployed_val = post_deployed

    twr_result = compute_twr_series(
        post_deployed_curve,
        daily_transfers,
        pre_flow_values=pre_deployed_curve,
        risk_free_rate=float(user_settings.risk_free_rate),
        trading_days=trading_days,
    )

    final_value_vnd = float(total_value_curve[-1])
    final_deployed_vnd = float(post_deployed_curve[-1])
    budget = float(total_budget_vnd)
    net_profit_vnd = final_value_vnd - budget
    net_profit_pct = net_profit_vnd / budget if budget > _CASH_EPS else 0.0

    # XIRR over transfers into deployed portfolio (negative) + terminal deployed value P_T (+).
    xirr_flows: list[tuple[date, float]] = [
        (ev.date, -ev.amount_vnd) for ev in ledger.cash_flows
    ]
    xirr_flows.append((clean_dates[-1], final_deployed_vnd))
    xirr_value = compute_xirr(xirr_flows)

    active_deployed = post_deployed_curve[post_deployed_curve > _CASH_EPS]
    avg_deployed_value = float(np.mean(active_deployed)) if active_deployed.size > 0 else 0.0
    if avg_deployed_value > _CASH_EPS and n_days > 0:
        annual_turnover = (
            (ledger.total_one_way_notional / avg_deployed_value)
            * (float(trading_days) / float(n_days))
        )
    else:
        annual_turnover = 0.0

    total_fees_and_tax = ledger.total_fees_and_tax_vnd
    cost_drag_pct = total_fees_and_tax / budget if budget > _CASH_EPS else 0.0
    sell_trades = [tr for tr in ledger.trades if tr.side == "sell"]
    sell_count = len(sell_trades)
    rebalance_sell_days = len({tr.date for tr in sell_trades})

    metrics = StrategyLabMetrics(
        total_budget_vnd=budget,
        total_invested_vnd=ledger.total_invested_vnd,
        ending_reserve_cash_vnd=ledger.reserve_cash_vnd,
        final_value_vnd=final_value_vnd,
        net_profit_vnd=net_profit_vnd,
        net_profit_pct=net_profit_pct,
        xirr=xirr_value,
        twr=twr_result.twr,
        annualized_volatility=twr_result.annualized_volatility,
        sharpe=twr_result.sharpe,
        max_drawdown=twr_result.max_drawdown,
        annual_turnover=annual_turnover,
        total_fees_and_tax_vnd=total_fees_and_tax,
        cost_drag_pct=cost_drag_pct,
        total_fees_vnd=ledger.total_fees_vnd,
        total_tax_vnd=ledger.total_tax_vnd,
        ending_residual_cash_vnd=ledger.residual_cash_vnd,
    )

    return StrategySeries(
        id=series_id,
        label=label,
        dates=clean_dates,
        total_value_vnd=tuple(float(v) for v in total_value_curve),
        invested_equity_vnd=tuple(float(v) for v in equity_curve),
        cash_vnd=tuple(float(v) for v in total_cash_curve),
        cumulative_contributed_vnd=tuple(float(v) for v in contributed_curve),
        twr_growth_100=tuple(float(v) for v in twr_result.growth_100),
        drawdown=tuple(float(v) for v in twr_result.drawdown),
        metrics=metrics,
        residual_cash_vnd=tuple(float(v) for v in residual_cash_curve),
        reserve_cash_vnd=tuple(float(v) for v in reserve_cash_curve),
        weight_snapshots=tuple(weight_snapshots),
        average_weights=_compute_average_weights(clean_symbols, weight_snapshots),
        trade_count=len(ledger.trades),
        sell_count=sell_count,
        rebalance_sell_days=rebalance_sell_days,
        cash_flows=tuple(ledger.cash_flows),
        trades=tuple(ledger.trades),
        warnings=tuple(warnings),
    )


__all__ = [
    "PortfolioLedger",
    "simulate_cash_flow_strategy",
]
