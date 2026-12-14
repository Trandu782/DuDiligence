"""Backwards-compatible re-export shim for :mod:`core.strategy_lab.cash_flows`."""

from __future__ import annotations

from core.strategy_lab.cash_flows import PortfolioLedger, simulate_cash_flow_strategy

__all__ = [
    "PortfolioLedger",
    "simulate_cash_flow_strategy",
]
