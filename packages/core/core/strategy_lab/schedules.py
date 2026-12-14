"""Backwards-compatible re-export shim for :mod:`core.strategy_lab.funding`."""

from __future__ import annotations

from core.strategy_lab.funding import (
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
