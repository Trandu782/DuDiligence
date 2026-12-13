"""Isolated BETA real-time intraday engine for the 499-ticker universe.

Zero database writes; feature-flagged behind ``INTRADAY_BETA_ENABLED=true``.
"""

from __future__ import annotations

from data.v2.intraday.blocks import compute_analytics_blocks
from data.v2.intraday.config import IntradaySettings
from data.v2.intraday.poller import IntradayPoller
from data.v2.intraday.providers import (
    FailoverIntradayProvider,
    IntradayBoardProvider,
    IntradayProviderError,
    SsiBoardProvider,
    VciBoardProvider,
    VpsBoardProvider,
)
from data.v2.intraday.schemas import (
    BreadthBlock,
    ForeignFlowBlock,
    IntradayAnalyticsBlocks,
    IntradayQuote,
    IntradaySnapshot,
    LiquidityBlock,
    MinuteBar,
    RawIntradayQuote,
    SectorSummaryItem,
    SessionPhase,
)
from data.v2.intraday.snapshot_store import IntradaySnapshotStore
from data.v2.intraday.stream_pure import (
    classify_session_phase,
    compute_effective_price,
    is_active_session,
    is_provisional_phase,
    record_poll_error,
    reduce_snapshot,
    seconds_until_next_session_open,
    to_ict,
    update_minute_bars,
)
from data.v2.intraday.symbol_set import (
    SymbolMeta,
    UniverseSymbolSet,
    load_universe_symbol_set,
)

__all__ = [
    "BreadthBlock",
    "FailoverIntradayProvider",
    "ForeignFlowBlock",
    "IntradayAnalyticsBlocks",
    "IntradayBoardProvider",
    "IntradayPoller",
    "IntradayProviderError",
    "IntradayQuote",
    "IntradaySettings",
    "IntradaySnapshot",
    "IntradaySnapshotStore",
    "LiquidityBlock",
    "MinuteBar",
    "RawIntradayQuote",
    "SectorSummaryItem",
    "SessionPhase",
    "SsiBoardProvider",
    "SymbolMeta",
    "UniverseSymbolSet",
    "VciBoardProvider",
    "VpsBoardProvider",
    "classify_session_phase",
    "compute_analytics_blocks",
    "compute_effective_price",
    "is_active_session",
    "is_provisional_phase",
    "load_universe_symbol_set",
    "record_poll_error",
    "reduce_snapshot",
    "seconds_until_next_session_open",
    "to_ict",
    "update_minute_bars",
]
