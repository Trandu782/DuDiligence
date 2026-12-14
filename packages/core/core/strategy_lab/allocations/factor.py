"""Factor/ranking allocation strategies: ``momentum_top_k`` and ``low_volatility_top_k``."""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.strategy_lab.allocations._helpers import (
    allocate_selected_indices,
    eligible_mask_from_returns,
    extract_causal_returns,
    uniform_weights,
)
from core.strategy_lab.interfaces import (
    MIN_ELIGIBLE_OBSERVATIONS,
    AllocationContext,
    Vector,
    allocation_strategies,
)

type TopKWeighting = Literal["equal", "inverse_volatility"]


class MomentumTopKParams(BaseModel):
    """Parameter schema for ``momentum_top_k``."""

    model_config = ConfigDict(extra="forbid")

    lookback_days: int = Field(
        default=126,
        ge=MIN_ELIGIBLE_OBSERVATIONS,
        le=756,
        description="Trailing trading days over which momentum is measured.",
    )
    skip_days: int = Field(
        default=21,
        ge=0,
        le=63,
        description=(
            "Most recent trading days excluded from the momentum return calculation "
            "to mitigate short-term reversal."
        ),
    )
    top_k: int = Field(
        default=5,
        ge=1,
        le=30,
        description="Number of highest-momentum eligible tickers to hold.",
    )
    weighting: TopKWeighting = Field(
        default="equal",
        description="Weighting among selected top-K tickers: equal or inverse_volatility.",
    )

    @model_validator(mode="after")
    def _validate_window(self) -> MomentumTopKParams:
        if self.lookback_days <= self.skip_days:
            raise ValueError(
                f"lookback_days ({self.lookback_days}) must be strictly greater than "
                f"skip_days ({self.skip_days})."
            )
        return self


@allocation_strategies.register(
    id="momentum_top_k",
    name="Momentum Top-K",
    description=(
        "Ranks eligible tickers by trailing return over lookback_days (excluding "
        "most recent skip_days) and allocates equal or inverse-volatility weights "
        "to the top_k tickers."
    ),
    parameter_schema=MomentumTopKParams,
)
class MomentumTopKStrategy:
    """Strictly causal cross-sectional momentum Top-K allocation strategy."""

    id: str = "momentum_top_k"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = MomentumTopKParams.model_validate(params or {})
        self.last_warning: str | None = None

    def target_weights(self, context: AllocationContext) -> Vector:
        self.last_warning = None
        n_assets = len(context.symbols)
        if n_assets == 0:
            return np.zeros(0, dtype=np.float64)

        returns = extract_causal_returns(context)
        n_rows = returns.shape[0]
        if n_rows < MIN_ELIGIBLE_OBSERVATIONS or n_rows <= self.params.skip_days:
            self.last_warning = (
                f"Insufficient history (< {MIN_ELIGIBLE_OBSERVATIONS} observations) for "
                f"{self.id}; fell back to equal weight (1/N)."
            )
            return uniform_weights(n_assets)

        start_idx = max(0, n_rows - self.params.lookback_days)
        full_window = returns[start_idx:n_rows]
        end_idx = n_rows - self.params.skip_days
        score_window = returns[start_idx:end_idx]

        eligible, vols = eligible_mask_from_returns(
            full_window, min_observations=MIN_ELIGIBLE_OBSERVATIONS
        )

        scored: list[tuple[float, int]] = []
        for idx in range(n_assets):
            if not bool(eligible[idx]):
                continue
            col = score_window[:, idx]
            finite_vals = col[np.isfinite(col)]
            if finite_vals.size == 0:
                continue
            cum_ret = float(np.prod(1.0 + finite_vals) - 1.0)
            if np.isfinite(cum_ret):
                scored.append((cum_ret, idx))

        if not scored:
            self.last_warning = (
                f"No symbols met >= {MIN_ELIGIBLE_OBSERVATIONS} finite observations for "
                f"{self.id}; fell back to equal weight (1/N)."
            )
            return uniform_weights(n_assets)

        # Highest momentum first; deterministic tie-break by asset index.
        scored.sort(key=lambda item: (-item[0], item[1]))
        k = min(self.params.top_k, len(scored))
        selected = [idx for _, idx in scored[:k]]
        return allocate_selected_indices(
            n_assets,
            selected,
            weighting=self.params.weighting,
            volatilities=vols,
        )


class LowVolatilityTopKParams(BaseModel):
    """Parameter schema for ``low_volatility_top_k``."""

    model_config = ConfigDict(extra="forbid")

    lookback_days: int = Field(
        default=126,
        ge=MIN_ELIGIBLE_OBSERVATIONS,
        le=756,
        description="Trailing trading days over which realized volatility is measured.",
    )
    top_k: int = Field(
        default=5,
        ge=1,
        le=30,
        description="Number of lowest-volatility eligible tickers to hold.",
    )
    weighting: TopKWeighting = Field(
        default="equal",
        description="Weighting among selected top-K tickers: equal or inverse_volatility.",
    )


@allocation_strategies.register(
    id="low_volatility_top_k",
    name="Low Volatility Top-K",
    description=(
        "Ranks eligible tickers by lowest realized volatility over lookback_days "
        "and allocates equal or inverse-volatility weights to the top_k tickers."
    ),
    parameter_schema=LowVolatilityTopKParams,
)
class LowVolatilityTopKStrategy:
    """Strictly causal cross-sectional low-volatility Top-K allocation strategy."""

    id: str = "low_volatility_top_k"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = LowVolatilityTopKParams.model_validate(params or {})
        self.last_warning: str | None = None

    def target_weights(self, context: AllocationContext) -> Vector:
        self.last_warning = None
        n_assets = len(context.symbols)
        if n_assets == 0:
            return np.zeros(0, dtype=np.float64)

        returns = extract_causal_returns(context)
        if returns.shape[0] < MIN_ELIGIBLE_OBSERVATIONS:
            self.last_warning = (
                f"Insufficient history (< {MIN_ELIGIBLE_OBSERVATIONS} observations) for "
                f"{self.id}; fell back to equal weight (1/N)."
            )
            return uniform_weights(n_assets)

        window = returns[-self.params.lookback_days :]
        eligible, vols = eligible_mask_from_returns(
            window,
            min_observations=MIN_ELIGIBLE_OBSERVATIONS,
            require_variance=True,
        )

        ranked: list[tuple[float, int]] = [
            (float(vols[idx]), idx) for idx in range(n_assets) if bool(eligible[idx])
        ]
        if not ranked:
            self.last_warning = (
                f"No symbols met >= {MIN_ELIGIBLE_OBSERVATIONS} finite non-flat observations "
                f"for {self.id}; fell back to equal weight (1/N)."
            )
            return uniform_weights(n_assets)

        # Lowest volatility first; deterministic tie-break by asset index.
        ranked.sort(key=lambda item: (item[0], item[1]))
        k = min(self.params.top_k, len(ranked))
        selected = [idx for _, idx in ranked[:k]]
        return allocate_selected_indices(
            n_assets,
            selected,
            weighting=self.params.weighting,
            volatilities=vols,
        )


__all__ = [
    "LowVolatilityTopKParams",
    "LowVolatilityTopKStrategy",
    "MomentumTopKParams",
    "MomentumTopKStrategy",
    "TopKWeighting",
]
