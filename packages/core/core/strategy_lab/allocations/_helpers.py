"""Shared causal history helpers for Strategy Lab allocation strategies."""

from __future__ import annotations

import numpy as np

from core.strategy_lab.interfaces import (
    MIN_ELIGIBLE_OBSERVATIONS,
    AllocationContext,
    Matrix,
    Vector,
)

_VOL_EPS = 1e-8
_WEIGHT_EPS = 1e-9


def extract_causal_returns(context: AllocationContext) -> Matrix:
    """Return strictly historical daily returns from ``context`` (up to ``t - 1``).

    Prefers ``context.returns_history`` when populated; falls back to computing
    simple returns from ``context.prices_history`` if ``returns_history`` is
    empty while at least two historical price rows exist.
    """
    returns = np.asarray(context.returns_history, dtype=np.float64)
    n_assets = len(context.symbols)
    if returns.ndim == 2 and returns.shape[0] > 0 and returns.shape[1] == n_assets:
        return returns

    prices = np.asarray(context.prices_history, dtype=np.float64)
    if prices.ndim == 2 and prices.shape[0] >= 2 and prices.shape[1] == n_assets:
        prev = prices[:-1]
        curr = prices[1:]
        valid = np.isfinite(prev) & np.isfinite(curr) & (prev > 0.0) & (curr > 0.0)
        derived = np.full((prices.shape[0], n_assets), np.nan, dtype=np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            derived[1:] = np.where(valid, (curr / prev) - 1.0, np.nan)
        return derived

    return np.empty((0, n_assets), dtype=np.float64)


def uniform_weights(n_assets: int) -> Vector:
    """Return uniform ``1 / n_assets`` weights."""
    if n_assets <= 0:
        return np.zeros(0, dtype=np.float64)
    return np.full(n_assets, 1.0 / float(n_assets), dtype=np.float64)


def equal_weights_on_mask(mask: np.ndarray) -> Vector:
    """Return equal weights over ``mask`` or uniform weights if none are True."""
    bool_mask = np.asarray(mask, dtype=bool)
    count = int(bool_mask.sum())
    if count == 0:
        return uniform_weights(bool_mask.size)
    weights = np.zeros(bool_mask.size, dtype=np.float64)
    weights[bool_mask] = 1.0 / float(count)
    return weights


def eligible_mask_from_returns(
    window_returns: Matrix,
    *,
    min_observations: int = MIN_ELIGIBLE_OBSERVATIONS,
    require_variance: bool = False,
) -> tuple[np.ndarray, Vector]:
    """Identify assets with ``>= min_observations`` finite returns and compute vols.

    Returns:
        ``(eligible_mask, volatilities)`` where ``volatilities[i]`` is the
        sample standard deviation (``ddof=1``) of finite returns for asset ``i``.
    """
    n_assets = window_returns.shape[1] if window_returns.ndim == 2 else 0
    if n_assets == 0 or window_returns.shape[0] == 0:
        return np.zeros(n_assets, dtype=bool), np.zeros(n_assets, dtype=np.float64)

    finite_counts = np.isfinite(window_returns).sum(axis=0)
    vols = np.zeros(n_assets, dtype=np.float64)
    for idx in range(n_assets):
        col = window_returns[:, idx]
        finite_vals = col[np.isfinite(col)]
        if finite_vals.size >= 2:
            vols[idx] = float(np.std(finite_vals, ddof=1))

    eligible = finite_counts >= min_observations
    if require_variance:
        eligible = eligible & np.isfinite(vols) & (vols > _VOL_EPS)
    return eligible, vols


def normalize_long_only(weights: Vector) -> Vector:
    """Clip negative dust and normalize positive weights to sum to 1.0."""
    arr = np.asarray(weights, dtype=np.float64).copy()
    arr = np.where(np.isfinite(arr) & (arr > _WEIGHT_EPS), arr, 0.0)
    total = float(np.sum(arr))
    if total <= _WEIGHT_EPS:
        return uniform_weights(arr.size)
    return arr / total


def allocate_selected_indices(
    n_assets: int,
    selected_indices: list[int],
    *,
    weighting: str,
    volatilities: Vector,
) -> Vector:
    """Assign equal or inverse-volatility weights across ``selected_indices``."""
    weights = np.zeros(n_assets, dtype=np.float64)
    if not selected_indices:
        return uniform_weights(n_assets)

    if weighting == "inverse_volatility":
        sel_vols = np.array([float(volatilities[i]) for i in selected_indices], dtype=np.float64)
        if bool(np.all(np.isfinite(sel_vols) & (sel_vols > _VOL_EPS))):
            inv = 1.0 / sel_vols
            inv /= float(np.sum(inv))
            for pos, asset_idx in enumerate(selected_indices):
                weights[asset_idx] = float(inv[pos])
            return weights

    share = 1.0 / float(len(selected_indices))
    for asset_idx in selected_indices:
        weights[asset_idx] = share
    return weights
