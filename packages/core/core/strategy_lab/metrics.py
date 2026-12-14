"""Financial performance metrics for cash-flow portfolio simulations.

Provides:
* :func:`compute_xirr` — money-weighted annualized internal rate of return via
  log-rescaled NPV evaluation and ``scipy.optimize.brentq`` bracket scanning.
* :func:`compute_twr_series` — daily time-weighted return on the deployed
  portfolio ``P_t = EquityValue_t + ResidualCash_t`` stripped of external
  transfers, with Sharpe parity matching ``core.backtest._sim.py``.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
from scipy.optimize import brentq

from core.risk._math import annualized_volatility as _annualized_volatility
from core.risk._math import mean_return as _mean_return
from core.strategy_lab.interfaces import DEFAULT_TRADING_DAYS, Vector

_ZERO_FLOW_EPS = 1e-12
_VALUE_EPS = 1e-12
_VOL_EPS = 1e-12

#: Positive-side scan grid radiating outward from 0.0 so economically sensible
#: rates are bracketed before extreme roots.
_XIRR_POS_GRID: tuple[float, ...] = (
    0.0,
    0.02,
    0.05,
    0.10,
    0.20,
    0.40,
    0.75,
    1.0,
    2.0,
    5.0,
    10.0,
    25.0,
    100.0,
    1_000.0,
    10_000.0,
    1_000_000.0,
)

#: Negative-side scan grid radiating outward from 0.0 toward the -100% asymptote.
_XIRR_NEG_GRID: tuple[float, ...] = (
    0.0,
    -0.02,
    -0.05,
    -0.10,
    -0.20,
    -0.35,
    -0.50,
    -0.65,
    -0.80,
    -0.90,
    -0.95,
    -0.98,
    -0.995,
    -0.999,
    -0.9999,
    -0.999999,
)


@dataclass(frozen=True)
class TwrSeriesResult:
    """Time-weighted daily returns, growth-of-100 curve, drawdown, and summary metrics."""

    daily_returns: Vector
    growth_100: Vector
    drawdown: Vector
    twr: float
    annualized_volatility: float
    sharpe: float | None
    max_drawdown: float


def compute_xirr(cash_flows: Sequence[tuple[date, float]]) -> float | None:
    """Compute the annualized internal rate of return (XIRR) for dated cash flows.

    Solves ``sum_k CF_k / (1 + r) ** ((d_k - d_0).days / 365.0) = 0`` for
    ``r > -1`` using ``scipy.optimize.brentq`` with overflow-safe log-rescaled
    NPV evaluation and outward bracket scanning from ``r = 0.0``.

    Cash flows on the same calendar date are summed before solving. Returns
    ``None`` cleanly (never raises) when the input has fewer than two non-zero
    flows, lacks both inflows and outflows, spans a single calendar day, or has
    no valid root in ``(-0.999999, 1_000_000]``.

    Args:
        cash_flows: Sequence of ``(date, amount)`` pairs using standard sign
            convention (transfers into deployed portfolio negative; withdrawals
            and terminal deployed value ``P_T`` positive).

    Returns:
        Annualized XIRR as a decimal fraction (e.g. ``0.12`` for 12%), or
        ``None`` when undefined or unsolvable.
    """
    if not cash_flows:
        return None

    aggregated: dict[date, float] = {}
    for flow_date, amount in cash_flows:
        val = float(amount)
        if not math.isfinite(val):
            return None
        aggregated[flow_date] = aggregated.get(flow_date, 0.0) + val

    cleaned = sorted(
        ((d, amt) for d, amt in aggregated.items() if abs(amt) > _ZERO_FLOW_EPS),
        key=lambda item: item[0],
    )
    if len(cleaned) < 2:
        return None

    d0 = cleaned[0][0]
    d_last = cleaned[-1][0]
    if d_last == d0:
        return None

    has_negative = any(amt < 0.0 for _, amt in cleaned)
    has_positive = any(amt > 0.0 for _, amt in cleaned)
    if not (has_negative and has_positive):
        return None

    years = np.array(
        [(flow_date - d0).days / 365.0 for flow_date, _ in cleaned],
        dtype=np.float64,
    )
    amounts = np.array([amt for _, amt in cleaned], dtype=np.float64)

    def scaled_npv(rate: float) -> float:
        """Evaluate ``exp(-M) * NPV(rate)`` where ``M = max(-t * ln(1 + r))``.

        Multiplying by the strictly positive scalar ``exp(-M)`` preserves all
        signs and roots while preventing float64 overflow near ``r -> -1``.
        """
        exponents = -years * math.log1p(rate)
        shift = float(np.max(exponents))
        return float(np.dot(amounts, np.exp(exponents - shift)))

    val_zero = scaled_npv(0.0)
    if abs(val_zero) <= _ZERO_FLOW_EPS:
        return 0.0

    # Scan outward from 0.0 alternating positive and negative steps so the root
    # closest to 0% is found first if multiple sign changes produce >1 root.
    brackets: list[tuple[float, float]] = []
    pos_pairs = list(itertools.pairwise(_XIRR_POS_GRID))
    neg_pairs = list(itertools.pairwise(_XIRR_NEG_GRID))
    max_steps = max(len(pos_pairs), len(neg_pairs))
    for idx in range(max_steps):
        if idx < len(pos_pairs):
            brackets.append(pos_pairs[idx])
        if idx < len(neg_pairs):
            lo, hi = neg_pairs[idx][1], neg_pairs[idx][0]
            brackets.append((lo, hi))

    for low, high in brackets:
        f_low = scaled_npv(low)
        f_high = scaled_npv(high)
        if not (math.isfinite(f_low) and math.isfinite(f_high)):
            continue
        if abs(f_low) <= _ZERO_FLOW_EPS:
            return float(low)
        if abs(f_high) <= _ZERO_FLOW_EPS:
            return float(high)
        if f_low * f_high < 0.0:
            try:
                root = float(brentq(scaled_npv, low, high, xtol=1e-12, rtol=1e-12, maxiter=200))
            except (ValueError, RuntimeError):
                continue
            if math.isfinite(root) and root > -1.0:
                return root

    return None


def compute_twr_series(
    deployed_values: Sequence[float] | Vector,
    cash_flows: Sequence[float] | Vector,
    *,
    pre_flow_values: Sequence[float] | Vector | None = None,
    flow_weight: float = 0.0,
    risk_free_rate: float = 0.0,
    trading_days: int = DEFAULT_TRADING_DAYS,
) -> TwrSeriesResult:
    """Compute daily time-weighted returns on the deployed portfolio ``P_t``.

    Strips external cash transfers ``CF_t`` on every trading day so TWR,
    annualized volatility, Sharpe, and drawdown measure pure investment
    performance independent of contribution timing.

    Sharpe ratio uses ``(mean_return(twr_daily, trading_days) - risk_free_rate)
    / annualized_volatility`` for exact parity with ``core.backtest._sim.py``,
    returning ``None`` when volatility is zero.

    Two linking modes are supported:

    1. **Exact two-stage sub-period linking** (when ``pre_flow_values`` is
       provided): separates day ``t`` into (a) market movement on prior capital
       ``pre_flow_values[t] / deployed_values[t - 1]`` and (b) post-transfer
       trading cost impact ``deployed_values[t] / (pre_flow_values[t] + CF_t)``.
    2. **Single-period sub-period / Modified Dietz formula** (when
       ``pre_flow_values`` is ``None``): computes
       ``(P_t - P_{t-1} - CF_t) / (P_{t-1} + flow_weight * CF_t)``, safely
       returning ``0.0`` when the denominator is ``<= 0``. Set ``flow_weight=0.0``
       for end-of-day transfers or ``flow_weight=1.0`` for start-of-day transfers
       (``P_t / (P_{t-1} + CF_t) - 1``).

    Args:
        deployed_values: End-of-day deployed portfolio values
            ``P_t = EquityValue_t + ResidualCash_t`` of length ``T``.
        cash_flows: External net transfers ``CF_t`` of length ``T`` (positive
            for transfers into the deployed portfolio, negative for withdrawals).
        pre_flow_values: Optional deployed values on day ``t`` after market
            price movement and overnight residual cash yield, immediately before
            applying ``cash_flows[t]`` and day ``t`` trades.
        flow_weight: Intra-day cash-flow weight in ``[0.0, 1.0]`` used only when
            ``pre_flow_values`` is ``None``.
        risk_free_rate: Annualized risk-free rate for Sharpe ratio calculation.
        trading_days: Trading sessions per year for annualization (default 252).

    Returns:
        :class:`TwrSeriesResult` containing aligned ``daily_returns``,
        ``growth_100``, ``drawdown`` (``<= 0``), and summary metrics.

    Raises:
        ValueError: If input lengths do not match or ``flow_weight`` is outside
            ``[0.0, 1.0]``.
    """
    if not 0.0 <= flow_weight <= 1.0:
        raise ValueError(f"flow_weight must be between 0.0 and 1.0; got {flow_weight}.")

    values = np.asarray(deployed_values, dtype=np.float64)
    flows = np.asarray(cash_flows, dtype=np.float64)
    if values.ndim != 1 or flows.ndim != 1 or values.shape[0] != flows.shape[0]:
        raise ValueError("deployed_values and cash_flows must be 1D sequences of equal length.")

    pre_values: Vector | None = None
    if pre_flow_values is not None:
        pre_values = np.asarray(pre_flow_values, dtype=np.float64)
        if pre_values.ndim != 1 or pre_values.shape[0] != values.shape[0]:
            raise ValueError("pre_flow_values must have the same length as deployed_values.")

    n_days = values.shape[0]
    if n_days == 0:
        empty = np.empty((0,), dtype=np.float64)
        return TwrSeriesResult(
            daily_returns=empty,
            growth_100=empty,
            drawdown=empty,
            twr=0.0,
            annualized_volatility=0.0,
            sharpe=None,
            max_drawdown=0.0,
        )

    daily_returns = np.zeros(n_days, dtype=np.float64)

    # Day 0: reflect any initial entry transaction cost (0.0 when fee == 0).
    cf0 = float(flows[0])
    v0 = float(values[0])
    if cf0 > _VALUE_EPS:
        daily_returns[0] = max(-1.0, (v0 - cf0) / cf0)

    for t in range(1, n_days):
        prev_v = float(values[t - 1])
        curr_v = float(values[t])
        cf_t = float(flows[t])

        if pre_values is not None:
            pre_v = float(pre_values[t])
            market_factor = pre_v / prev_v if prev_v > _VALUE_EPS else 1.0
            post_flow_capital = pre_v + cf_t
            cost_factor = curr_v / post_flow_capital if post_flow_capital > _VALUE_EPS else 1.0
            ret = market_factor * cost_factor - 1.0
        elif prev_v <= _VALUE_EPS:
            ret = (curr_v - cf_t) / cf_t if cf_t > _VALUE_EPS else 0.0
        else:
            denom = prev_v + flow_weight * cf_t
            ret = (curr_v - prev_v - cf_t) / denom if denom > _VALUE_EPS else 0.0

        daily_returns[t] = max(-1.0, ret) if math.isfinite(ret) else 0.0

    growth_100 = 100.0 * np.cumprod(1.0 + daily_returns)
    peak = np.maximum.accumulate(growth_100)
    drawdown = np.where(peak > 0.0, growth_100 / peak - 1.0, 0.0)
    max_drawdown = float(-np.min(drawdown)) if drawdown.size > 0 else 0.0

    n_periods = n_days - 1
    if n_periods <= 0:
        twr = 0.0
    else:
        total_growth = float(growth_100[-1] / 100.0)
        if total_growth <= 0.0:
            twr = -1.0
        else:
            twr = float(total_growth ** (float(trading_days) / float(n_periods)) - 1.0)

    # Exclude day 0 (entry day before first market interval) from return stats.
    market_returns = daily_returns[1:]
    vol = _annualized_volatility(market_returns, trading_days)
    ann_mean = _mean_return(market_returns, trading_days)
    sharpe = (ann_mean - float(risk_free_rate)) / vol if vol > _VOL_EPS else None

    return TwrSeriesResult(
        daily_returns=daily_returns,
        growth_100=growth_100,
        drawdown=drawdown,
        twr=twr,
        annualized_volatility=vol,
        sharpe=sharpe,
        max_drawdown=max_drawdown,
    )


__all__ = [
    "TwrSeriesResult",
    "compute_twr_series",
    "compute_xirr",
]
