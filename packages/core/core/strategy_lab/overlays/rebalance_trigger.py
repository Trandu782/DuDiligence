"""Rebalance triggers: ``none``, ``calendar``, and ``threshold_band``.

Reuses :class:`core.rebalance.policies.threshold_band.ThresholdBand` for drift
band detection and optional gross-turnover capping.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from core.rebalance.interfaces import RebalanceContext
from core.rebalance.policies.threshold_band import ThresholdBand
from core.strategy_lab.funding.schedules import select_cadence_indices
from core.strategy_lab.interfaces import Vector

type RebalanceTriggerMode = Literal["none", "calendar", "threshold_band"]
type CalendarRebalanceFrequency = Literal[
    "weekly", "biweekly", "monthly", "quarterly", "annual"
]

_DRIFT_EPS = 1e-9


class RebalanceTriggerParams(BaseModel):
    """Parameter schema for ``rebalance_trigger``."""

    model_config = ConfigDict(extra="forbid")

    mode: RebalanceTriggerMode = Field(
        default="none",
        description=(
            "Rebalance trigger mode: 'none' (no active selling to rebalance), "
            "'calendar' (periodic schedule), or 'threshold_band' (drift-triggered)."
        ),
    )
    frequency: CalendarRebalanceFrequency = Field(
        default="monthly",
        description=(
            "Calendar rebalance cadence used when mode='calendar': weekly, "
            "biweekly, monthly, quarterly, or annual."
        ),
    )
    drift_band: float = Field(
        default=0.05,
        ge=0.0,
        le=1.0,
        description=(
            "Absolute weight-drift band used when mode='threshold_band' "
            "(e.g. 0.05 == +/- 5 percentage points)."
        ),
    )
    turnover_cap: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Optional gross turnover cap passed through to ThresholdBand "
            "when mode='threshold_band'."
        ),
    )


def select_rebalance_indices(
    dates: Sequence[date],
    *,
    frequency: CalendarRebalanceFrequency,
) -> tuple[int, ...]:
    """Select trading-day indices matching ``frequency`` on ``dates``.

    Supports ``weekly``, ``biweekly``, ``monthly`` (via
    :func:`select_cadence_indices`), plus ``quarterly`` (every 3 months from
    the start month) and ``annual`` (every 12 months from the start month).
    """
    if not dates:
        return ()

    if frequency in ("weekly", "biweekly", "monthly"):
        return select_cadence_indices(dates, frequency=frequency)

    step_months = 3 if frequency == "quarterly" else 12
    start_ym = dates[0].year * 12 + dates[0].month
    selected: list[int] = []
    seen: set[int] = set()
    for idx, day in enumerate(dates):
        bucket = (day.year * 12 + day.month - start_ym) // step_months
        if bucket not in seen:
            seen.add(bucket)
            selected.append(idx)

    return tuple(selected) if selected else (0,)


class RebalanceTrigger:
    """Evaluates whether and how a portfolio should rebalance on a given day."""

    def __init__(self, params: RebalanceTriggerParams | dict[str, object] | None = None) -> None:
        if isinstance(params, RebalanceTriggerParams):
            self.params = params
        else:
            self.params = RebalanceTriggerParams.model_validate(params or {})
        self._calendar_indices: set[int] = set()
        self._threshold_policy: ThresholdBand | None = (
            ThresholdBand(
                {
                    "band": self.params.drift_band,
                    "turnover_cap": self.params.turnover_cap,
                }
            )
            if self.params.mode == "threshold_band"
            else None
        )

    @property
    def mode(self) -> RebalanceTriggerMode:
        """Return the configured trigger mode."""
        return self.params.mode

    def prepare(self, dates: Sequence[date]) -> None:
        """Precompute calendar rebalance indices for ``dates``."""
        if self.params.mode == "calendar":
            self._calendar_indices = set(
                select_rebalance_indices(dates, frequency=self.params.frequency)
            )
        else:
            self._calendar_indices = set()

    def is_calendar_day(self, day_index: int) -> bool:
        """Return True if ``day_index`` is a scheduled calendar rebalance day."""
        return self.params.mode == "calendar" and day_index in self._calendar_indices

    def evaluate_threshold_band(
        self,
        *,
        symbols: Sequence[str],
        current_weights: Vector,
        target_weights: Vector,
        total_value: float,
    ) -> tuple[bool, Vector]:
        """Check whether drift breaches ``drift_band`` via :class:`ThresholdBand`.

        Returns:
            ``(triggered, effective_target_weights)``. When ``triggered`` is
            False, ``effective_target_weights`` equals ``current_weights``.
        """
        if self._threshold_policy is None or len(symbols) == 0:
            return False, target_weights

        curr_map = {sym: float(current_weights[i]) for i, sym in enumerate(symbols)}
        targ_map = {sym: float(target_weights[i]) for i, sym in enumerate(symbols)}
        cash_weight = max(0.0, 1.0 - float(np.sum(current_weights)))

        ctx = RebalanceContext(
            current_weights=curr_map,
            cash_weight=cash_weight,
            target_weights=targ_map,
            total_value=float(total_value),
        )
        decision = self._threshold_policy.decide(ctx)

        breached = any(
            abs(float(decision.effective_targets.get(sym, 0.0)) - curr_map[sym]) > _DRIFT_EPS
            for sym in symbols
        )
        if not breached:
            return False, current_weights.copy()

        if self.params.turnover_cap is None:
            return True, np.asarray(target_weights, dtype=np.float64).copy()

        effective = np.array(
            [max(0.0, float(decision.effective_targets.get(sym, 0.0))) for sym in symbols],
            dtype=np.float64,
        )
        eff_sum = float(np.sum(effective))
        if eff_sum > 1.0:
            effective /= eff_sum
        return True, effective


__all__ = [
    "CalendarRebalanceFrequency",
    "RebalanceTrigger",
    "RebalanceTriggerMode",
    "RebalanceTriggerParams",
    "select_rebalance_indices",
]
