"""Causal trend-filter cash overlay (``trend_filter_cash``).

Evaluated strictly at ``t - 1`` (the final row of the causal history slice):

* ``scope="benchmark"``: when benchmark close ``< SMA(sma_window)``, target
  equity weights rotate to ``0%`` (held in ``residual_cash``).
* ``scope="per_stock"``: when an individual stock's close ``< SMA(sma_window)``,
  that stock's target weight rotates to ``residual_cash`` (leaving remaining
  risk-on stocks unscaled when ``reallocate_cash=False``, or re-normalized to
  the original equity total when ``reallocate_cash=True``).
"""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from core.strategy_lab.interfaces import Matrix, Vector

type TrendFilterScope = Literal["benchmark", "per_stock"]

_WEIGHT_EPS = 1e-12


class TrendFilterCashParams(BaseModel):
    """Parameter schema for the optional ``trend_filter_cash`` overlay."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(
        default=False,
        description="Enable the binary SMA trend-filter cash overlay.",
    )
    scope: TrendFilterScope = Field(
        default="benchmark",
        description=(
            "Trend signal scope: 'benchmark' rotates the entire portfolio to cash "
            "when the benchmark closes below its SMA; 'per_stock' filters each "
            "ticker against its own SMA."
        ),
    )
    sma_window: int = Field(
        default=200,
        ge=20,
        le=300,
        description="Simple moving average window in trading days (20 to 300).",
    )
    reallocate_cash: bool = Field(
        default=False,
        description=(
            "Only applies when scope='per_stock'. When False, risk-off stock "
            "weights rotate to residual_cash; when True, remaining risk-on "
            "stocks are re-normalized."
        ),
    )


def _is_above_sma(series: Vector, window: int) -> bool:
    """Return True if the last price (at ``t - 1``) is >= its ``window``-day SMA.

    Returns True during warmup (fewer than ``window`` finite positive prices)
    or when the latest observation is non-finite so the overlay never triggers
    spurious exits without sufficient history.
    """
    arr = np.asarray(series, dtype=np.float64)
    if arr.ndim != 1 or arr.size < window:
        return True
    last_val = float(arr[-1])
    if not math.isfinite(last_val) or last_val <= 0.0:
        return True
    tail = arr[-window:]
    valid = np.isfinite(tail) & (tail > 0.0)
    if int(valid.sum()) < window:
        return True
    sma = float(np.mean(tail))
    return last_val >= sma


class TrendFilterCashOverlay:
    """Causal SMA trend-filter cash overlay evaluated strictly at ``t - 1``."""

    id: str = "trend_filter_cash"

    def __init__(self, params: TrendFilterCashParams | dict[str, object] | None = None) -> None:
        if isinstance(params, TrendFilterCashParams):
            self.params = params
        else:
            self.params = TrendFilterCashParams.model_validate(params or {})

    @property
    def enabled(self) -> bool:
        """Return whether this overlay is active."""
        return self.params.enabled

    def risk_on_mask(
        self,
        *,
        n_assets: int,
        prices_history: Matrix,
        benchmark_history: Vector | None = None,
    ) -> tuple[tuple[bool, ...], str | None]:
        """Return per-asset risk-on flags at ``t - 1`` and any warning."""
        if not self.params.enabled or n_assets <= 0:
            return tuple(True for _ in range(max(0, n_assets))), None

        window = self.params.sma_window
        if self.params.scope == "benchmark":
            if benchmark_history is None:
                warning = (
                    "trend_filter_cash (scope='benchmark') was enabled without a "
                    "benchmark price series; overlay stayed risk-on."
                )
                return tuple(True for _ in range(n_assets)), warning
            is_on = _is_above_sma(benchmark_history, window)
            return tuple(is_on for _ in range(n_assets)), None

        prices = np.asarray(prices_history, dtype=np.float64)
        if prices.ndim != 2 or prices.shape[1] != n_assets or prices.shape[0] < window:
            return tuple(True for _ in range(n_assets)), None

        flags = tuple(_is_above_sma(prices[:, idx], window) for idx in range(n_assets))
        return flags, None

    def apply(
        self,
        target_weights: Vector,
        *,
        prices_history: Matrix,
        benchmark_history: Vector | None = None,
    ) -> tuple[Vector, str | None]:
        """Apply the causal trend filter to ``target_weights`` using data up to ``t - 1``."""
        weights = np.asarray(target_weights, dtype=np.float64).copy()
        n_assets = weights.size
        if not self.params.enabled or n_assets == 0:
            return weights, None

        mask_tuple, warning = self.risk_on_mask(
            n_assets=n_assets,
            prices_history=prices_history,
            benchmark_history=benchmark_history,
        )
        mask = np.asarray(mask_tuple, dtype=bool)
        if bool(mask.all()):
            return weights, warning

        orig_sum = float(np.sum(weights))
        filtered = np.where(mask, weights, 0.0)
        rem_sum = float(np.sum(filtered))

        if (
            self.params.scope == "per_stock"
            and self.params.reallocate_cash
            and rem_sum > _WEIGHT_EPS
            and orig_sum > _WEIGHT_EPS
        ):
            filtered = filtered * (orig_sum / rem_sum)

        return filtered, warning


__all__ = [
    "TrendFilterCashOverlay",
    "TrendFilterCashParams",
    "TrendFilterScope",
]
