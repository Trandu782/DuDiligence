"""Static and rule-based allocation strategies: ``equal_weight`` and ``custom_weights``."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.strategy_lab.allocations._helpers import (
    eligible_mask_from_returns,
    equal_weights_on_mask,
    extract_causal_returns,
    uniform_weights,
)
from core.strategy_lab.interfaces import (
    MIN_ELIGIBLE_OBSERVATIONS,
    AllocationContext,
    Vector,
    allocation_strategies,
)


class EqualWeightParams(BaseModel):
    """Parameter schema for ``equal_weight`` (takes no extra parameters)."""

    model_config = ConfigDict(extra="forbid")


@allocation_strategies.register(
    id="equal_weight",
    name="Equal Weight (1/N)",
    description="Assigns equal 1/N target weights across eligible tickers.",
    parameter_schema=EqualWeightParams,
)
class EqualWeightStrategy:
    """Assign ``1 / K`` across eligible tickers (falling back to ``1 / N``)."""

    id: str = "equal_weight"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = EqualWeightParams.model_validate(params or {})
        self.last_warning: str | None = None

    def target_weights(self, context: AllocationContext) -> Vector:
        self.last_warning = None
        n_assets = len(context.symbols)
        if n_assets == 0:
            return np.zeros(0, dtype=np.float64)

        returns = extract_causal_returns(context)
        if returns.shape[0] >= MIN_ELIGIBLE_OBSERVATIONS:
            eligible, _ = eligible_mask_from_returns(
                returns, min_observations=MIN_ELIGIBLE_OBSERVATIONS
            )
            if int(eligible.sum()) > 0:
                return equal_weights_on_mask(eligible)

        return uniform_weights(n_assets)


class CustomWeightsParams(BaseModel):
    """Parameter schema for ``custom_weights``."""

    model_config = ConfigDict(extra="forbid")

    weights: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "Mapping of ticker symbol to non-negative weight. Normalized to sum "
            "to 1.0 across active tickers in the simulation."
        ),
    )

    @field_validator("weights")
    @classmethod
    def _validate_weights(cls, value: dict[str, float]) -> dict[str, float]:
        normalized: dict[str, float] = {}
        for raw_sym, raw_w in value.items():
            sym = raw_sym.strip().upper()
            if not sym:
                raise ValueError("Custom weight ticker symbol must not be empty.")
            w = float(raw_w)
            if not math.isfinite(w) or w < 0.0:
                raise ValueError(
                    f"Custom weight for {sym} must be finite and non-negative; got {raw_w}."
                )
            normalized[sym] = w
        return normalized


@allocation_strategies.register(
    id="custom_weights",
    name="Custom Weights",
    description=(
        "Fixed user-supplied target weights (validated non-negative and "
        "normalized to sum to 1.0 across active tickers)."
    ),
    parameter_schema=CustomWeightsParams,
)
class CustomWeightsStrategy:
    """Apply fixed user-supplied weights normalized across active tickers."""

    id: str = "custom_weights"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = CustomWeightsParams.model_validate(params or {})
        self.last_warning: str | None = None

    def target_weights(self, context: AllocationContext) -> Vector:
        self.last_warning = None
        n_assets = len(context.symbols)
        if n_assets == 0:
            return np.zeros(0, dtype=np.float64)

        raw = np.array(
            [float(self.params.weights.get(sym.upper(), 0.0)) for sym in context.symbols],
            dtype=np.float64,
        )
        total = float(np.sum(raw))
        if total <= 1e-12:
            self.last_warning = (
                "Custom weights had zero total weight across active tickers; "
                "fell back to equal weight (1/N)."
            )
            return uniform_weights(n_assets)

        return raw / total


__all__ = [
    "CustomWeightsParams",
    "CustomWeightsStrategy",
    "EqualWeightParams",
    "EqualWeightStrategy",
]
