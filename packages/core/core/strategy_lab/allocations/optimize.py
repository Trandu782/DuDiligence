"""Optimization-backed allocation strategies reusing ``core.optimize``.

Registers:
* ``min_variance``
* ``max_sharpe``
* ``inverse_volatility``

All three solve strictly causally over trailing ``lookback_days`` returns up to
``t - 1`` with a ``>= 60`` finite-observation eligibility floor and graceful
fallback to previous or equal weights.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

# Importing core.optimize ensures built-in objectives, constraints, estimators,
# and solvers are registered before solve_strategy_weights runs.
import core.optimize as _core_optimize  # noqa: F401
from core.backtest._sim import solve_strategy_weights
from core.optimize.interfaces import ConstraintSpec
from core.strategy_lab.allocations._helpers import (
    extract_causal_returns,
    uniform_weights,
)
from core.strategy_lab.interfaces import (
    MIN_ELIGIBLE_OBSERVATIONS,
    AllocationContext,
    Vector,
    allocation_strategies,
)


class _OptimizeAllocationParams(BaseModel):
    """Shared parameter schema for solver-backed allocation strategies."""

    model_config = ConfigDict(extra="forbid")

    lookback_days: int = Field(
        default=252,
        ge=MIN_ELIGIBLE_OBSERVATIONS,
        le=1260,
        description="Trailing trading days of strictly causal history used for estimation.",
    )
    max_weight: float = Field(
        default=1.0,
        gt=0.0,
        le=1.0,
        description="Maximum weight per ticker as a fraction (e.g. 0.40 == 40%).",
    )
    max_sector_weight: float | None = Field(
        default=None,
        gt=0.0,
        le=1.0,
        description="Optional maximum combined weight per sector when sectors are provided.",
    )


class MinVarianceParams(_OptimizeAllocationParams):
    """Parameter schema for ``min_variance``."""


class MaxSharpeParams(_OptimizeAllocationParams):
    """Parameter schema for ``max_sharpe``."""


class InverseVolatilityParams(_OptimizeAllocationParams):
    """Parameter schema for ``inverse_volatility``."""


class _BaseOptimizeAllocationStrategy:
    """Shared causal solver driver delegating to ``core.optimize``."""

    id: str
    goal_id: str
    params: _OptimizeAllocationParams

    def __init__(self) -> None:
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

        constraint_specs: list[ConstraintSpec] = []
        if self.params.max_weight < 1.0 - 1e-9:
            constraint_specs.append(
                ConstraintSpec(
                    id="max_weight",
                    params={"max_weight": float(self.params.max_weight)},
                )
            )
        if self.params.max_sector_weight is not None and context.sectors:
            constraint_specs.append(
                ConstraintSpec(
                    id="max_sector_weight",
                    params={"max_sector_weight": float(self.params.max_sector_weight)},
                )
            )

        prev_weights: Vector | None = None
        if (
            context.current_weights.size == n_assets
            and float(np.sum(context.current_weights)) > 1e-6
        ):
            prev_weights = context.current_weights

        weights, warning = solve_strategy_weights(
            goal_id=self.goal_id,
            window_returns=window,
            symbols=context.symbols,
            constraint_specs=constraint_specs,
            risk_free_rate=float(context.user_settings.risk_free_rate),
            sectors=context.sectors,
            previous_weights=prev_weights,
            min_observations=MIN_ELIGIBLE_OBSERVATIONS,
        )
        self.last_warning = warning
        return weights


@allocation_strategies.register(
    id="min_variance",
    name="Minimum Variance",
    description=(
        "Sample-covariance minimum-variance optimization reusing core.optimize, "
        "respecting max_weight and optional max_sector_weight."
    ),
    parameter_schema=MinVarianceParams,
)
class MinVarianceStrategy(_BaseOptimizeAllocationStrategy):
    """Minimum-variance allocation solved strictly causally over trailing returns."""

    id: str = "min_variance"
    goal_id: str = "min_variance"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__()
        self.params = MinVarianceParams.model_validate(params or {})


@allocation_strategies.register(
    id="max_sharpe",
    name="Max Sharpe (Tangency)",
    description=(
        "Sample-mean / sample-covariance tangency portfolio using "
        "UserSettings.risk_free_rate, respecting max_weight and optional max_sector_weight."
    ),
    parameter_schema=MaxSharpeParams,
)
class MaxSharpeStrategy(_BaseOptimizeAllocationStrategy):
    """Maximum-Sharpe tangency allocation solved strictly causally."""

    id: str = "max_sharpe"
    goal_id: str = "max_sharpe"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__()
        self.params = MaxSharpeParams.model_validate(params or {})


@allocation_strategies.register(
    id="inverse_volatility",
    name="Inverse Volatility",
    description=(
        "Weights proportional to 1 / sigma_i over lookback_days reusing "
        "core.optimize.objectives.inverse_volatility and respecting max_weight."
    ),
    parameter_schema=InverseVolatilityParams,
)
class InverseVolatilityStrategy(_BaseOptimizeAllocationStrategy):
    """Inverse-volatility allocation reusing ``core.optimize.objectives.inverse_volatility``."""

    id: str = "inverse_volatility"
    goal_id: str = "inverse_volatility"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__()
        self.params = InverseVolatilityParams.model_validate(params or {})


__all__ = [
    "InverseVolatilityParams",
    "InverseVolatilityStrategy",
    "MaxSharpeParams",
    "MaxSharpeStrategy",
    "MinVarianceParams",
    "MinVarianceStrategy",
]
