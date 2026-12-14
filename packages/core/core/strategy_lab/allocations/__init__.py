"""Axis 2 allocation and signal strategies for Strategy Lab.

Importing this package registers all eight built-in :class:`AllocationStrategy`
implementations in :data:`core.strategy_lab.interfaces.allocation_strategies`:

* ``equal_weight``
* ``min_variance``
* ``max_sharpe``
* ``inverse_volatility``
* ``custom_weights``
* ``momentum_top_k``
* ``low_volatility_top_k``
* ``quality_value_top_k``
"""

from __future__ import annotations

from core.strategy_lab.allocations.factor import (
    LowVolatilityTopKParams,
    LowVolatilityTopKStrategy,
    MomentumTopKParams,
    MomentumTopKStrategy,
    TopKWeighting,
)
from core.strategy_lab.allocations.optimize import (
    InverseVolatilityParams,
    InverseVolatilityStrategy,
    MaxSharpeParams,
    MaxSharpeStrategy,
    MinVarianceParams,
    MinVarianceStrategy,
)
from core.strategy_lab.allocations.quality_value_top_k import (
    QualityValueMetric,
    QualityValueScoring,
    QualityValueTopKParams,
    QualityValueTopKStrategy,
    QualityValueWeighting,
)
from core.strategy_lab.allocations.static import (
    CustomWeightsParams,
    CustomWeightsStrategy,
    EqualWeightParams,
    EqualWeightStrategy,
)

__all__ = [
    "CustomWeightsParams",
    "CustomWeightsStrategy",
    "EqualWeightParams",
    "EqualWeightStrategy",
    "InverseVolatilityParams",
    "InverseVolatilityStrategy",
    "LowVolatilityTopKParams",
    "LowVolatilityTopKStrategy",
    "MaxSharpeParams",
    "MaxSharpeStrategy",
    "MinVarianceParams",
    "MinVarianceStrategy",
    "MomentumTopKParams",
    "MomentumTopKStrategy",
    "QualityValueMetric",
    "QualityValueScoring",
    "QualityValueTopKParams",
    "QualityValueTopKStrategy",
    "QualityValueWeighting",
    "TopKWeighting",
]
