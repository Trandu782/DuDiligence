"""Axis 1 funding schedules package for Strategy Lab.

Importing this package registers all five built-in :class:`FundingSchedule`
implementations in :data:`core.strategy_lab.interfaces.funding_schedules`.
"""

from __future__ import annotations

from core.strategy_lab.funding.schedules import (
    CadenceFrequency,
    ContributeUnderweightDcaParams,
    ContributeUnderweightDcaSchedule,
    DipBoostedDcaParams,
    DipBoostedDcaSchedule,
    FixedDcaParams,
    FixedDcaSchedule,
    LumpSumParams,
    LumpSumSchedule,
    ValueAveragingParams,
    ValueAveragingSchedule,
    select_cadence_indices,
)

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
