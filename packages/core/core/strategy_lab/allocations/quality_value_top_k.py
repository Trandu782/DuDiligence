"""Point-in-time fundamental Quality-Value Top-K allocation strategy.

Ranks tickers cross-sectionally by high profitability (``roe``) and attractive
valuation (low positive ``pe`` and/or ``pb``) using strictly causal
point-in-time snapshots (45-day lag after Q1-Q3 quarter-end, 90-day lag after
Q4/FY year-end).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from core.strategy_lab.allocations._helpers import (
    allocate_selected_indices,
    eligible_mask_from_returns,
    extract_causal_returns,
    uniform_weights,
)
from core.strategy_lab.interfaces import (
    AllocationContext,
    Vector,
    allocation_strategies,
    resolve_point_in_time_fundamental,
)

type QualityValueMetric = Literal["pe", "pb", "pe_pb"]
type QualityValueScoring = Literal["rank", "zscore"]
type QualityValueWeighting = Literal["equal", "inverse_vol", "inverse_volatility"]

_CAP_EPS = 1e-12
_MAX_CAP_ITERATIONS = 64
_ZSCORE_CLIP = 3.0


class QualityValueTopKParams(BaseModel):
    """Parameter schema for ``quality_value_top_k``."""

    model_config = ConfigDict(extra="forbid")

    top_k: int = Field(
        default=5,
        ge=1,
        le=30,
        description="Number of highest-scoring quality-value tickers to hold.",
    )
    value_metric: QualityValueMetric = Field(
        default="pe",
        description=(
            "Valuation multiple paired with ROE: 'pe' (low positive P/E), "
            "'pb' (low positive P/B), or 'pe_pb' (average of both when available)."
        ),
    )
    scoring: QualityValueScoring = Field(
        default="rank",
        description="Cross-sectional scoring method: 'rank' (percentile rank) or 'zscore'.",
    )
    weighting: QualityValueWeighting = Field(
        default="equal",
        description="Weighting among selected top-K tickers: 'equal' or 'inverse_vol'.",
    )
    lookback_days: int = Field(
        default=126,
        ge=20,
        le=756,
        description="Trailing trading days used to estimate volatility for inverse_vol weighting.",
    )
    max_weight: float = Field(
        default=1.0,
        gt=0.0,
        le=1.0,
        description="Maximum weight per ticker as a fraction (e.g. 0.35 == 35%).",
    )
    max_sector_weight: float | None = Field(
        default=None,
        gt=0.0,
        le=1.0,
        description="Optional maximum combined weight per sector when sectors are provided.",
    )
    max_debt_to_equity: float | None = Field(
        default=None,
        gt=0.0,
        description=(
            "Optional maximum debt-to-equity ratio filter (excludes higher-leverage tickers)."
        ),
    )


def _rank_scores(values: Sequence[float], *, higher_is_better: bool) -> list[float]:
    """Compute cross-sectional average-tie percentile ranks in ``[0.0, 1.0]``."""
    n = len(values)
    if n == 0:
        return []
    if n == 1:
        return [1.0]

    order = sorted(range(n), key=lambda i: values[i], reverse=not higher_is_better)
    # Assign 0 .. n-1 ascending ranks where higher rank == better.
    ranks = [0.0] * n
    pos = 0
    while pos < n:
        end = pos + 1
        while end < n and math.isclose(
            values[order[end]], values[order[pos]], rel_tol=0.0, abs_tol=1e-12
        ):
            end += 1
        avg_rank = 0.5 * (pos + (end - 1)) / float(n - 1)
        for k in range(pos, end):
            ranks[order[k]] = avg_rank
        pos = end
    return ranks


def _zscore_scores(values: Sequence[float], *, higher_is_better: bool) -> list[float]:
    """Compute cross-sectional z-scores clipped to ``[-3, 3]``."""
    n = len(values)
    if n == 0:
        return []
    arr = np.asarray(values, dtype=np.float64)
    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=0))
    if not math.isfinite(std) or std <= 1e-12:
        return [0.0] * n
    sign = 1.0 if higher_is_better else -1.0
    z = sign * (arr - mean) / std
    clipped = np.clip(z, -_ZSCORE_CLIP, _ZSCORE_CLIP)
    return [float(x) for x in clipped]


def _score_series(
    values: Sequence[float],
    *,
    higher_is_better: bool,
    scoring: QualityValueScoring,
) -> list[float]:
    if scoring == "zscore":
        return _zscore_scores(values, higher_is_better=higher_is_better)
    return _rank_scores(values, higher_is_better=higher_is_better)


def _apply_weight_and_sector_caps(
    weights: Vector,
    *,
    symbols: tuple[str, ...],
    max_weight: float,
    max_sector_weight: float | None,
    sectors: Mapping[str, str] | None,
) -> Vector:
    """Enforce per-asset ``max_weight`` and optional ``max_sector_weight`` caps.

    Redistributes excess weight proportionally to uncapped active tickers whose
    sectors also have remaining headroom. If every active ticker hits a cap,
    returns the capped vector summing to ``<= 1.0`` without violating any cap.
    """
    arr = np.asarray(weights, dtype=np.float64).copy()
    n = arr.size
    if n == 0:
        return arr

    has_asset_cap = max_weight < 1.0 - _CAP_EPS
    has_sector_cap = (
        max_sector_weight is not None
        and max_sector_weight < 1.0 - _CAP_EPS
        and bool(sectors)
    )
    if not has_asset_cap and not has_sector_cap:
        return arr

    active = arr > _CAP_EPS
    if not bool(np.any(active)):
        return arr

    sector_of: list[str | None] = [
        sectors.get(sym) if sectors is not None else None for sym in symbols
    ]
    target_total = min(1.0, float(np.sum(arr)))

    for _ in range(_MAX_CAP_ITERATIONS):
        changed = False

        if has_asset_cap:
            over = arr > max_weight + _CAP_EPS
            if bool(np.any(over)):
                arr = np.where(over, max_weight, arr)
                changed = True

        if has_sector_cap and max_sector_weight is not None:
            sector_totals: dict[str, float] = {}
            for idx in range(n):
                sec = sector_of[idx]
                if sec is not None and arr[idx] > _CAP_EPS:
                    sector_totals[sec] = sector_totals.get(sec, 0.0) + float(arr[idx])
            for sec, sec_sum in sector_totals.items():
                if sec_sum > max_sector_weight + _CAP_EPS:
                    scale = max_sector_weight / sec_sum
                    for idx in range(n):
                        if sector_of[idx] == sec and arr[idx] > _CAP_EPS:
                            arr[idx] *= scale
                    changed = True

        current_total = float(np.sum(arr))
        deficit = target_total - current_total
        if deficit <= _CAP_EPS:
            if not changed:
                break
            continue

        # Identify active tickers with remaining headroom on both asset and sector caps.
        sector_totals_now: dict[str, float] = {}
        if has_sector_cap:
            for idx in range(n):
                sec = sector_of[idx]
                if sec is not None and arr[idx] > _CAP_EPS:
                    sector_totals_now[sec] = sector_totals_now.get(sec, 0.0) + float(arr[idx])

        headroom_indices: list[int] = []
        for idx in range(n):
            if not bool(active[idx]):
                continue
            if has_asset_cap and arr[idx] >= max_weight - _CAP_EPS:
                continue
            if has_sector_cap and max_sector_weight is not None:
                sec = sector_of[idx]
                if (
                    sec is not None
                    and sector_totals_now.get(sec, 0.0) >= max_sector_weight - _CAP_EPS
                ):
                    continue
            headroom_indices.append(idx)

        if not headroom_indices:
            break

        base_sum = sum(float(arr[i]) for i in headroom_indices)
        if base_sum <= _CAP_EPS:
            add_each = deficit / float(len(headroom_indices))
            for idx in headroom_indices:
                arr[idx] += add_each
        else:
            for idx in headroom_indices:
                arr[idx] += deficit * (float(arr[idx]) / base_sum)

    # Final defensive clamp so floating-point dust never breaches caps.
    if has_asset_cap:
        arr = np.minimum(arr, max_weight)
    if has_sector_cap and max_sector_weight is not None:
        sector_totals_final: dict[str, float] = {}
        for idx in range(n):
            sec = sector_of[idx]
            if sec is not None and arr[idx] > _CAP_EPS:
                sector_totals_final[sec] = sector_totals_final.get(sec, 0.0) + float(arr[idx])
        for sec, sec_sum in sector_totals_final.items():
            if sec_sum > max_sector_weight + _CAP_EPS:
                scale = max_sector_weight / sec_sum
                for idx in range(n):
                    if sector_of[idx] == sec and arr[idx] > _CAP_EPS:
                        arr[idx] *= scale

    return arr


@allocation_strategies.register(
    id="quality_value_top_k",
    name="Quality-Value Top-K",
    description=(
        "Composite rank/z-score of high ROE and low positive P/E or P/B using "
        "point-in-time lagged financial ratios (45-day Q1-Q3 / 90-day Q4-FY lag), "
        "selecting top_k tickers with equal or inverse-volatility weights."
    ),
    parameter_schema=QualityValueTopKParams,
)
class QualityValueTopKStrategy:
    """Strictly causal point-in-time Quality-Value Top-K allocation strategy."""

    id: str = "quality_value_top_k"
    requires_fundamentals: bool = True

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = QualityValueTopKParams.model_validate(params or {})
        self.last_warning: str | None = None

    def target_weights(self, context: AllocationContext) -> Vector:
        self.last_warning = None
        n_assets = len(context.symbols)
        if n_assets == 0:
            return np.zeros(0, dtype=np.float64)

        snapshots_by_symbol = context.fundamental_snapshots or {}
        metric = self.params.value_metric
        scoring = self.params.scoring
        max_de = self.params.max_debt_to_equity

        eligible_indices: list[int] = []
        roes: list[float] = []
        pes: list[float | None] = []
        pbs: list[float | None] = []
        missing_symbols: list[str] = []

        for idx, sym in enumerate(context.symbols):
            sym_snaps = snapshots_by_symbol.get(sym) or snapshots_by_symbol.get(sym.upper())
            snap = resolve_point_in_time_fundamental(sym_snaps, as_of=context.current_date)
            if snap is None:
                missing_symbols.append(sym)
                continue

            roe = snap.roe
            if roe is None or not math.isfinite(roe):
                missing_symbols.append(sym)
                continue

            pe = (
                snap.pe
                if (snap.pe is not None and math.isfinite(snap.pe) and snap.pe > 0.0)
                else None
            )
            pb = (
                snap.pb
                if (snap.pb is not None and math.isfinite(snap.pb) and snap.pb > 0.0)
                else None
            )

            # Exclude negative-earnings / missing valuation tickers per selected value_metric.
            if metric == "pe" and pe is None:
                if snap.pe is None:
                    missing_symbols.append(sym)
                continue
            if metric == "pb" and pb is None:
                if snap.pb is None:
                    missing_symbols.append(sym)
                continue
            if metric == "pe_pb" and pe is None and pb is None:
                if snap.pe is None and snap.pb is None:
                    missing_symbols.append(sym)
                continue

            if (
                max_de is not None
                and snap.debt_to_equity is not None
                and math.isfinite(snap.debt_to_equity)
                and snap.debt_to_equity > max_de
            ):
                continue

            eligible_indices.append(idx)
            roes.append(float(roe))
            pes.append(float(pe) if pe is not None else None)
            pbs.append(float(pb) if pb is not None else None)

        if not eligible_indices:
            self.last_warning = (
                f"Fundamental ratio coverage gap for {self.id}: no tickers had eligible "
                f"point-in-time ratio data (after 45/90-day reporting lag); fell back to "
                f"equal weight (1/N)."
            )
            return _apply_weight_and_sector_caps(
                uniform_weights(n_assets),
                symbols=context.symbols,
                max_weight=self.params.max_weight,
                max_sector_weight=self.params.max_sector_weight,
                sectors=context.sectors,
            )

        if missing_symbols:
            self.last_warning = (
                f"Fundamental ratio coverage gap for {self.id}: missing point-in-time "
                f"ratio data for {', '.join(missing_symbols)} (after 45/90-day reporting lag); "
                f"allocated across {len(eligible_indices)} eligible ticker(s)."
            )

        # Cross-sectional quality score (higher ROE is better).
        roe_scores = _score_series(roes, higher_is_better=True, scoring=scoring)

        # Cross-sectional value score (lower positive P/E and/or P/B is better).
        pe_positions = [i for i, v in enumerate(pes) if v is not None]
        pb_positions = [i for i, v in enumerate(pbs) if v is not None]

        pe_score_map: dict[int, float] = {}
        if metric in ("pe", "pe_pb") and pe_positions:
            pe_vals = [float(pes[i]) for i in pe_positions]  # type: ignore[arg-type]
            for pos, sc in zip(
                pe_positions,
                _score_series(pe_vals, higher_is_better=False, scoring=scoring),
                strict=True,
            ):
                pe_score_map[pos] = sc

        pb_score_map: dict[int, float] = {}
        if metric in ("pb", "pe_pb") and pb_positions:
            pb_vals = [float(pbs[i]) for i in pb_positions]  # type: ignore[arg-type]
            for pos, sc in zip(
                pb_positions,
                _score_series(pb_vals, higher_is_better=False, scoring=scoring),
                strict=True,
            ):
                pb_score_map[pos] = sc

        scored: list[tuple[float, int]] = []
        for pos, asset_idx in enumerate(eligible_indices):
            val_components: list[float] = []
            if pos in pe_score_map:
                val_components.append(pe_score_map[pos])
            if pos in pb_score_map:
                val_components.append(pb_score_map[pos])
            val_score = sum(val_components) / float(len(val_components))
            composite = 0.5 * roe_scores[pos] + 0.5 * val_score
            scored.append((composite, asset_idx))

        # Highest composite score first; deterministic tie-break by asset index.
        scored.sort(key=lambda item: (-item[0], item[1]))
        k = min(self.params.top_k, len(scored))
        selected = [asset_idx for _, asset_idx in scored[:k]]

        weighting_mode = (
            "inverse_volatility"
            if self.params.weighting in ("inverse_vol", "inverse_volatility")
            else "equal"
        )
        vols = np.zeros(n_assets, dtype=np.float64)
        if weighting_mode == "inverse_volatility":
            returns = extract_causal_returns(context)
            if returns.shape[0] >= 2:
                window = returns[-self.params.lookback_days :]
                _, vols = eligible_mask_from_returns(
                    window, min_observations=2, require_variance=True
                )

        raw_weights = allocate_selected_indices(
            n_assets,
            selected,
            weighting=weighting_mode,
            volatilities=vols,
        )
        return _apply_weight_and_sector_caps(
            raw_weights,
            symbols=context.symbols,
            max_weight=self.params.max_weight,
            max_sector_weight=self.params.max_sector_weight,
            sectors=context.sectors,
        )


__all__ = [
    "QualityValueMetric",
    "QualityValueScoring",
    "QualityValueTopKParams",
    "QualityValueTopKStrategy",
    "QualityValueWeighting",
]
