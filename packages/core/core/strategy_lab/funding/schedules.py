"""Axis 1 funding schedules registered in :data:`funding_schedules`.

Implements five budget-bounded Vietnamese retail funding schedules matching
``docs/strategy-lab/BETA_PLAN.md`` Section 3 Axis 1:

* ``lump_sum`` — deploys 100% of ``total_budget`` on session 0 (``reserve_cash == 0``).
* ``fixed_dca`` — deploys periodic tranches on weekly, biweekly, or monthly
  cadence, never exceeding ``reserve_cash``.
* ``contribute_underweight_dca`` — same cadence as ``fixed_dca`` with
  ``contribute_only=True`` (zero sells, zero sell tax).
* ``dip_boosted_dca`` — splits ``total_budget`` into ``base_share`` periodic
  DCA plus ``reserve_share`` tactical dip reserve deployed on drawdown triggers
  with optional ``cooldown_days``.
* ``value_averaging`` — targets ``V_0* = C_base``,
  ``V_k* = V_{k-1}* (1 + g_period) + C_base``, computing
  ``c_k = max(0, V_k* - V_k^pre)`` capped by ``max_contribution`` and
  ``reserve_cash`` (optionally trimming excess when ``allow_selling_excess=True``).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.strategy_lab.interfaces import (
    FundingContext,
    FundingDecision,
    funding_schedules,
)

type CadenceFrequency = Literal["weekly", "biweekly", "monthly"]

_EPS = 1e-9


def select_cadence_indices(
    dates: Sequence[date],
    *,
    frequency: CadenceFrequency,
    day_of_month: int = 1,
    day_of_week: int = 0,
) -> tuple[int, ...]:
    """Select trading-day indices matching ``frequency`` on ``dates``.

    Handles weekends and Vietnamese market holidays gracefully:
    * ``monthly``: for each ``(year, month)``, picks the first trading day with
      ``d.day >= day_of_month``.
    * ``weekly`` / ``biweekly``: groups sessions by ISO week and picks the first
      trading day with ``d.weekday() >= day_of_week`` (falling back to the last
      trading day of that week when holidays shorten the week). ``biweekly``
      selects every second ISO week starting from the first week.

    Always returns at least ``(0,)`` when ``dates`` is non-empty.
    """
    if not dates:
        return ()

    selected: list[int] = []
    if frequency == "monthly":
        month_groups: list[list[int]] = []
        current_key: tuple[int, int] | None = None
        for idx, day in enumerate(dates):
            key = (day.year, day.month)
            if key != current_key:
                month_groups.append([])
                current_key = key
            month_groups[-1].append(idx)

        for indices in month_groups:
            chosen = next((i for i in indices if dates[i].day >= day_of_month), None)
            if chosen is not None:
                selected.append(chosen)
    else:
        week_groups: list[list[int]] = []
        current_week: tuple[int, int] | None = None
        for idx, day in enumerate(dates):
            iso = day.isocalendar()
            week_key = (iso.year, iso.week)
            if week_key != current_week:
                week_groups.append([])
                current_week = week_key
            week_groups[-1].append(idx)

        step = 2 if frequency == "biweekly" else 1
        for group_pos in range(0, len(week_groups), step):
            indices = week_groups[group_pos]
            chosen = next((i for i in indices if dates[i].weekday() >= day_of_week), None)
            if chosen is None:
                chosen = indices[-1]
            selected.append(chosen)

    if not selected:
        return (0,)
    return tuple(selected)


# -- 1. Lump Sum -------------------------------------------------------------


class LumpSumParams(BaseModel):
    """Parameter schema for ``lump_sum`` (takes no extra parameters)."""

    model_config = ConfigDict(extra="forbid")


@funding_schedules.register(
    id="lump_sum",
    name="Lump Sum",
    description="Deploys 100% of total budget on the first trading session.",
    parameter_schema=LumpSumParams,
)
class LumpSumSchedule:
    """Deploy 100% of ``total_budget`` on day 0 (leaving ``reserve_cash == 0``)."""

    id: str = "lump_sum"
    contribute_only: bool = False

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = LumpSumParams.model_validate(params or {})
        self._total_budget: float = 0.0

    def prepare(self, dates: Sequence[date], total_budget: float) -> None:
        self._total_budget = float(total_budget)

    def decide(self, context: FundingContext) -> FundingDecision:
        if context.day_index == 0 and context.reserve_cash > _EPS:
            amount = min(self._total_budget, context.reserve_cash)
            return FundingDecision(
                cash_flow_vnd=amount,
                contribute_only=False,
                kind="lump_sum",
                note="Initial 100% lump-sum deployment",
                trigger_rebalance=True,
            )
        return FundingDecision()


# -- 2. Fixed DCA ------------------------------------------------------------


class FixedDcaParams(BaseModel):
    """Parameter schema for ``fixed_dca``."""

    model_config = ConfigDict(extra="forbid")

    frequency: CadenceFrequency = Field(
        default="monthly",
        description="Contribution cadence: weekly, biweekly, or monthly.",
    )
    day_of_month: int = Field(
        default=1,
        ge=1,
        le=28,
        description="Target calendar day of month (1-28) used when frequency is monthly.",
    )
    day_of_week: int = Field(
        default=0,
        ge=0,
        le=4,
        description="Target weekday (0=Monday .. 4=Friday) used for weekly/biweekly cadence.",
    )
    periodic_amount: float | None = Field(
        default=None,
        gt=0.0,
        description=(
            "Optional fixed VND amount per period. When omitted, total_budget is "
            "divided equally across all scheduled periods. Never exceeds reserve_cash."
        ),
    )


@funding_schedules.register(
    id="fixed_dca",
    name="Fixed DCA",
    description=(
        "Invests equal periodic tranches on a weekly, biweekly, or monthly schedule "
        "capped strictly by available reserve_cash."
    ),
    parameter_schema=FixedDcaParams,
)
class FixedDcaSchedule:
    """Periodic fixed-amount dollar-cost averaging capped by ``reserve_cash``."""

    id: str = "fixed_dca"
    contribute_only: bool = False

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = FixedDcaParams.model_validate(params or {})
        self._scheduled_indices: tuple[int, ...] = ()
        self._scheduled_set: set[int] = set()
        self._last_scheduled_index: int = -1
        self._tranche_amount: float = 0.0

    def prepare(self, dates: Sequence[date], total_budget: float) -> None:
        self._scheduled_indices = select_cadence_indices(
            dates,
            frequency=self.params.frequency,
            day_of_month=self.params.day_of_month,
            day_of_week=self.params.day_of_week,
        )
        self._scheduled_set = set(self._scheduled_indices)
        self._last_scheduled_index = self._scheduled_indices[-1] if self._scheduled_indices else -1
        if self.params.periodic_amount is not None:
            self._tranche_amount = float(self.params.periodic_amount)
        elif self._scheduled_indices:
            self._tranche_amount = float(total_budget) / float(len(self._scheduled_indices))
        else:
            self._tranche_amount = 0.0

    def decide(self, context: FundingContext) -> FundingDecision:
        if context.day_index not in self._scheduled_set or context.reserve_cash <= _EPS:
            return FundingDecision()

        if (
            self.params.periodic_amount is None
            and context.day_index == self._last_scheduled_index
        ):
            # Deploy exact remaining reserve_cash on final tranche (including any accrued yield).
            amount = context.reserve_cash
        else:
            amount = min(self._tranche_amount, context.reserve_cash)

        return FundingDecision(
            cash_flow_vnd=amount,
            contribute_only=self.contribute_only,
            kind="dca",
            note=f"Scheduled {self.params.frequency} DCA contribution",
            trigger_rebalance=True,
        )


# -- 3. Contribute-to-Underweight DCA ----------------------------------------


class ContributeUnderweightDcaParams(FixedDcaParams):
    """Parameter schema for ``contribute_underweight_dca`` (same cadence as ``fixed_dca``)."""


@funding_schedules.register(
    id="contribute_underweight_dca",
    name="Contribute-to-Underweight DCA",
    description=(
        "Periodic DCA directing new cash strictly to underweight holdings without "
        "selling existing shares (zero sell tax and sell-side brokerage drag)."
    ),
    parameter_schema=ContributeUnderweightDcaParams,
)
class ContributeUnderweightDcaSchedule(FixedDcaSchedule):
    """Periodic DCA that rebalances solely via new inflows (``contribute_only=True``)."""

    id: str = "contribute_underweight_dca"
    contribute_only: bool = True

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = ContributeUnderweightDcaParams.model_validate(params or {})
        self._scheduled_indices = ()
        self._scheduled_set = set()
        self._last_scheduled_index = -1
        self._tranche_amount = 0.0


# -- 4. Dip-Boosted DCA ------------------------------------------------------


class DipBoostedDcaParams(BaseModel):
    """Parameter schema for ``dip_boosted_dca``."""

    model_config = ConfigDict(extra="forbid")

    frequency: CadenceFrequency = Field(
        default="monthly",
        description="Base DCA cadence: weekly, biweekly, or monthly.",
    )
    day_of_month: int = Field(
        default=1,
        ge=1,
        le=28,
        description="Target calendar day of month (1-28) for monthly base DCA.",
    )
    day_of_week: int = Field(
        default=0,
        ge=0,
        le=4,
        description="Target weekday (0=Monday .. 4=Friday) for weekly/biweekly base DCA.",
    )
    base_share: float = Field(
        default=0.75,
        gt=0.0,
        lt=1.0,
        description="Fraction of total_budget deployed via base periodic DCA.",
    )
    reserve_share: float = Field(
        default=0.25,
        gt=0.0,
        lt=1.0,
        description="Fraction of total_budget held in tactical reserve for drawdown dips.",
    )
    drawdown_thresholds: tuple[float, ...] = Field(
        default=(-0.10, -0.20),
        min_length=1,
        description=(
            "Negative drawdown thresholds (e.g. (-0.10, -0.20) for -10% and -20%) "
            "that each trigger an equal tranche of the tactical reserve."
        ),
    )
    trigger_source: Literal["benchmark", "portfolio"] = Field(
        default="benchmark",
        description=(
            "Drawdown signal source: benchmark (falling back to portfolio if no "
            "benchmark series is supplied) or portfolio."
        ),
    )
    cooldown_days: int = Field(
        default=0,
        ge=0,
        description="Minimum trading days required between reserve tranche deployments.",
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_aliases(cls, data: Any) -> Any:
        """Accept ``reserve_fraction`` / ``drawdown_trigger`` aliases and reconcile shares."""
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        if "reserve_fraction" in payload and "reserve_share" not in payload:
            payload["reserve_share"] = payload.pop("reserve_fraction")
        if "drawdown_trigger" in payload and "drawdown_thresholds" not in payload:
            trigger = payload.pop("drawdown_trigger")
            payload["drawdown_thresholds"] = (
                (trigger,) if isinstance(trigger, int | float) else trigger
            )
        has_base = "base_share" in payload
        has_reserve = "reserve_share" in payload
        if has_reserve and not has_base and isinstance(payload["reserve_share"], int | float):
            payload["base_share"] = 1.0 - float(payload["reserve_share"])
        elif has_base and not has_reserve and isinstance(payload["base_share"], int | float):
            payload["reserve_share"] = 1.0 - float(payload["base_share"])
        return payload

    @field_validator("drawdown_thresholds")
    @classmethod
    def _validate_thresholds(cls, value: tuple[float, ...]) -> tuple[float, ...]:
        """Validate thresholds are strictly in (-1, 0), unique, and ordered shallow-to-deep."""
        if not value:
            raise ValueError("drawdown_thresholds must contain at least one threshold.")
        for threshold in value:
            if not -1.0 < threshold < 0.0:
                raise ValueError(
                    "Each drawdown threshold must be strictly between -1.0 and 0.0 "
                    f"(e.g. -0.10 for -10%); got {threshold}."
                )
        ordered = tuple(sorted(set(value), reverse=True))
        if len(ordered) != len(value):
            raise ValueError("drawdown_thresholds must not contain duplicate values.")
        return ordered

    @model_validator(mode="after")
    def _validate_share_sum(self) -> DipBoostedDcaParams:
        """Ensure ``base_share + reserve_share == 1.0``."""
        if abs((self.base_share + self.reserve_share) - 1.0) > 1e-6:
            raise ValueError(
                f"base_share ({self.base_share}) + reserve_share ({self.reserve_share}) "
                "must equal 1.0."
            )
        return self


@funding_schedules.register(
    id="dip_boosted_dca",
    name="Dip-Boosted DCA",
    description=(
        "Splits total_budget into base periodic DCA (base_share) plus a tactical "
        "reserve (reserve_share) deployed when benchmark or portfolio drawdown "
        "breaches configured thresholds."
    ),
    parameter_schema=DipBoostedDcaParams,
)
class DipBoostedDcaSchedule:
    """Base DCA paired with drawdown-triggered reserve deployment and cooldown."""

    id: str = "dip_boosted_dca"
    contribute_only: bool = False

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = DipBoostedDcaParams.model_validate(params or {})
        self._scheduled_indices: tuple[int, ...] = ()
        self._scheduled_set: set[int] = set()
        self._last_scheduled_index: int = -1
        self._base_tranche: float = 0.0
        self._base_remaining: float = 0.0
        self._dip_pool_remaining: float = 0.0
        self._tier_tranche: float = 0.0
        self._fired_tiers: list[bool] = []
        self._last_dip_day: int | None = None

    def prepare(self, dates: Sequence[date], total_budget: float) -> None:
        self._scheduled_indices = select_cadence_indices(
            dates,
            frequency=self.params.frequency,
            day_of_month=self.params.day_of_month,
            day_of_week=self.params.day_of_week,
        )
        self._scheduled_set = set(self._scheduled_indices)
        self._last_scheduled_index = self._scheduled_indices[-1] if self._scheduled_indices else -1

        dip_pool = float(total_budget) * self.params.reserve_share
        base_budget = float(total_budget) - dip_pool

        self._base_remaining = base_budget
        self._dip_pool_remaining = dip_pool
        self._base_tranche = (
            base_budget / float(len(self._scheduled_indices))
            if self._scheduled_indices
            else 0.0
        )
        n_tiers = len(self.params.drawdown_thresholds)
        self._tier_tranche = dip_pool / float(n_tiers)
        self._fired_tiers = [False] * n_tiers
        self._last_dip_day = None

    def decide(self, context: FundingContext) -> FundingDecision:
        if context.reserve_cash <= _EPS:
            return FundingDecision()

        base_amount = 0.0
        if context.day_index in self._scheduled_set and self._base_remaining > _EPS:
            if context.day_index == self._last_scheduled_index:
                base_amount = self._base_remaining
            else:
                base_amount = min(self._base_tranche, self._base_remaining)
            self._base_remaining = max(0.0, self._base_remaining - base_amount)

        dip_amount = 0.0
        triggered_labels: list[str] = []
        if self._dip_pool_remaining > _EPS:
            if (
                self.params.trigger_source == "benchmark"
                and context.benchmark_drawdown is not None
            ):
                active_dd = context.benchmark_drawdown
            else:
                active_dd = context.portfolio_drawdown

            for idx, threshold in enumerate(self.params.drawdown_thresholds):
                if self._fired_tiers[idx]:
                    continue
                if (
                    self.params.cooldown_days > 0
                    and self._last_dip_day is not None
                    and (context.day_index - self._last_dip_day) < self.params.cooldown_days
                ):
                    break
                if active_dd <= threshold + 1e-12:
                    unfired_left = sum(1 for fired in self._fired_tiers if not fired)
                    if unfired_left == 1:
                        slice_amount = self._dip_pool_remaining
                    else:
                        slice_amount = min(self._tier_tranche, self._dip_pool_remaining)
                    self._dip_pool_remaining = max(0.0, self._dip_pool_remaining - slice_amount)
                    self._fired_tiers[idx] = True
                    self._last_dip_day = context.day_index
                    dip_amount += slice_amount
                    triggered_labels.append(f"{threshold * 100:.0f}%")
                    if self.params.cooldown_days > 0:
                        break

        total_amount = min(base_amount + dip_amount, context.reserve_cash)
        if total_amount <= _EPS:
            return FundingDecision()

        kind = "dip_boost" if dip_amount > _EPS else "dca"
        note = (
            f"Dip reserve triggered at {', '.join(triggered_labels)}"
            if triggered_labels
            else f"Base {self.params.frequency} DCA contribution"
        )
        return FundingDecision(
            cash_flow_vnd=total_amount,
            contribute_only=False,
            kind=kind,
            note=note,
            trigger_rebalance=True,
        )


# -- 5. Value Averaging ------------------------------------------------------


class ValueAveragingParams(BaseModel):
    """Parameter schema for ``value_averaging``."""

    model_config = ConfigDict(extra="forbid")

    frequency: CadenceFrequency = Field(
        default="monthly",
        description="Valuation and contribution cadence: weekly, biweekly, or monthly.",
    )
    day_of_month: int = Field(
        default=1,
        ge=1,
        le=28,
        description="Target calendar day of month (1-28) for monthly cadence.",
    )
    day_of_week: int = Field(
        default=0,
        ge=0,
        le=4,
        description="Target weekday (0=Monday .. 4=Friday) for weekly/biweekly cadence.",
    )
    target_monthly_growth_pct: float = Field(
        default=0.01,
        ge=0.0,
        le=0.50,
        description="Target monthly portfolio growth rate as a fraction (e.g. 0.01 == 1%/month).",
    )
    max_contribution_multiplier: float = Field(
        default=2.0,
        ge=1.0,
        le=10.0,
        description=(
            "Maximum single-period contribution as a multiple of C_base (used when "
            "max_contribution is omitted)."
        ),
    )
    max_contribution: float | None = Field(
        default=None,
        gt=0.0,
        description="Optional explicit single-period contribution cap in VND.",
    )
    allow_selling_excess: bool = Field(
        default=False,
        description=(
            "When True, sells excess holdings back to reserve_cash whenever deployed "
            "portfolio value exceeds the target value path."
        ),
    )


@funding_schedules.register(
    id="value_averaging",
    name="Value Averaging",
    description=(
        "Targets V_0* = C_base and V_k* = V_{k-1}*(1 + g_period) + C_base, "
        "contributing c_k = max(0, V_k* - V_k^pre) capped by max_contribution "
        "and reserve_cash."
    ),
    parameter_schema=ValueAveragingParams,
)
class ValueAveragingSchedule:
    """Edleson value averaging along a deterministic growing target-value path."""

    id: str = "value_averaging"
    contribute_only: bool = False

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = ValueAveragingParams.model_validate(params or {})
        self._scheduled_indices: tuple[int, ...] = ()
        self._scheduled_set: set[int] = set()
        self._base_tranche: float = 0.0
        self._period_growth: float = 0.0
        self._prev_target_value: float = 0.0
        self._period_counter: int = 0

    def prepare(self, dates: Sequence[date], total_budget: float) -> None:
        self._scheduled_indices = select_cadence_indices(
            dates,
            frequency=self.params.frequency,
            day_of_month=self.params.day_of_month,
            day_of_week=self.params.day_of_week,
        )
        self._scheduled_set = set(self._scheduled_indices)
        self._base_tranche = (
            float(total_budget) / float(len(self._scheduled_indices))
            if self._scheduled_indices
            else 0.0
        )

        monthly_rate = self.params.target_monthly_growth_pct
        if self.params.frequency == "monthly":
            self._period_growth = monthly_rate
        elif self.params.frequency == "biweekly":
            self._period_growth = (1.0 + monthly_rate) ** (12.0 / 26.0) - 1.0
        else:
            self._period_growth = (1.0 + monthly_rate) ** (12.0 / 52.0) - 1.0

        self._prev_target_value = 0.0
        self._period_counter = 0

    def decide(self, context: FundingContext) -> FundingDecision:
        if context.day_index not in self._scheduled_set:
            return FundingDecision()

        if self._period_counter == 0:
            target_value = self._base_tranche
        else:
            target_value = (
                self._prev_target_value * (1.0 + self._period_growth) + self._base_tranche
            )
        self._prev_target_value = target_value
        self._period_counter += 1

        required = target_value - context.portfolio_value
        if required > _EPS:
            max_single = (
                float(self.params.max_contribution)
                if self.params.max_contribution is not None
                else self._base_tranche * self.params.max_contribution_multiplier
            )
            amount = min(required, max_single, context.reserve_cash)
            if amount <= _EPS:
                return FundingDecision()
            return FundingDecision(
                cash_flow_vnd=amount,
                contribute_only=False,
                kind="value_averaging",
                note=f"Value averaging target {target_value:,.0f} VND",
                trigger_rebalance=True,
            )

        if required < -_EPS and self.params.allow_selling_excess:
            return FundingDecision(
                cash_flow_vnd=required,
                contribute_only=False,
                kind="withdrawal",
                note=f"Value averaging excess trim to {target_value:,.0f} VND",
                trigger_rebalance=False,
            )

        return FundingDecision()


__all__ = [
    "CadenceFrequency",
    "ContributeUnderweightDcaParams",
    "ContributeUnderweightDcaSchedule",
    "DipBoostedDcaParams",
    "DipBoostedDcaSchedule",
    "FixedDcaParams",
    "FixedDcaSchedule",
    "LumpSumParams",
    "LumpSumSchedule",
    "ValueAveragingParams",
    "ValueAveragingSchedule",
    "select_cadence_indices",
]
