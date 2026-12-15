"""BETA real-time intraday API routes (feature-flagged via ``INTRADAY_BETA_ENABLED``).

Thin FastAPI layer: validates query parameters, delegates to :class:`IntradayPoller`,
and returns typed Pydantic v2 responses with ``Cache-Control: no-store``.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from core.validation import TickerSymbol
from data.context import get_context
from data.v2.intraday.config import IntradaySettings
from data.v2.intraday.poller import IntradayPoller
from data.v2.intraday.schemas import (
    IntradayAnalyticsBlocks,
    IntradayIndexQuote,
    IntradayQuote,
    IntradaySnapshot,
    MinuteBar,
    SessionPhase,
)
from data.v2.intraday.stream_pure import classify_session_phase, to_ict
from data.v2.intraday.symbol_set import load_universe_symbol_set

router = APIRouter(prefix="/intraday", tags=["intraday"])

BoardSortField = Literal[
    "symbol",
    "effective_price",
    "change",
    "change_pct",
    "high_price",
    "low_price",
    "total_volume",
    "total_value",
    "foreign_net_vol",
]
SortDirection = Literal["asc", "desc"]


class IntradayStatusResponse(BaseModel):
    """Health and freshness metadata for the BETA intraday engine."""

    enabled: bool
    session_phase: SessionPhase
    provider_used: str | None = None
    as_of: datetime | None = None
    stale_seconds: float = 0.0
    ticker_count: int = 0
    is_provisional: bool = False
    error_count: int = 0


class IntradayBoardResponse(BaseModel):
    """Filtered and sorted intraday board plus pre-aggregated analytics blocks."""

    as_of: datetime | None = None
    session_phase: SessionPhase
    provider_used: str | None = None
    is_provisional: bool = False
    stale_seconds: float = 0.0
    total_count: int = 0
    filtered_count: int = 0
    items: list[IntradayQuote] = Field(default_factory=list)
    indices: list[IntradayIndexQuote] = Field(default_factory=list)
    blocks: IntradayAnalyticsBlocks = Field(default_factory=IntradayAnalyticsBlocks)


class IntradayQuotesResponse(BaseModel):
    """Lightweight quote subset for explicit ticker lists."""

    as_of: datetime | None = None
    session_phase: SessionPhase
    provider_used: str | None = None
    is_provisional: bool = False
    stale_seconds: float = 0.0
    quotes: dict[str, IntradayQuote] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)


class IntradayBarsResponse(BaseModel):
    """Current-session 1-minute OHLCV bars for a single ticker."""

    symbol: str
    session_phase: SessionPhase
    as_of: datetime | None = None
    bars: list[MinuteBar] = Field(default_factory=list)


class IntradayRefreshResponse(BaseModel):
    """Result of a coalesced manual refresh request."""

    refreshed: bool
    cooldown_remaining_seconds: float = 0.0
    status: IntradayStatusResponse


def build_default_intraday_poller(settings: IntradaySettings) -> IntradayPoller:
    """Create the default :class:`IntradayPoller` wired to the active V2 universe."""
    return IntradayPoller(
        settings=settings,
        symbol_set_loader=lambda: load_universe_symbol_set(get_context().session_factory),
    )


def _resolve_poller(request: Request) -> IntradayPoller | None:
    """Return the active poller, or ``None`` when ``INTRADAY_BETA_ENABLED`` is false."""
    poller = getattr(request.app.state, "intraday_poller", None)
    if isinstance(poller, IntradayPoller):
        return poller

    settings = IntradaySettings()
    if not settings.enabled:
        return None

    # Serverless cold-start fallback when lifespan did not pre-initialize the poller.
    poller = build_default_intraday_poller(settings)
    request.app.state.intraday_poller = poller
    return poller


def _require_poller(request: Request) -> IntradayPoller:
    poller = _resolve_poller(request)
    if poller is None:
        raise HTTPException(
            status_code=503,
            detail="Intraday BETA engine is disabled (set INTRADAY_BETA_ENABLED=true).",
        )
    return poller


def _status_from_snapshot(
    *,
    enabled: bool,
    snapshot: IntradaySnapshot | None,
    fallback_phase: SessionPhase,
) -> IntradayStatusResponse:
    if snapshot is None:
        return IntradayStatusResponse(
            enabled=enabled,
            session_phase=fallback_phase,
            provider_used=None,
            as_of=None,
            stale_seconds=0.0,
            ticker_count=0,
            is_provisional=False,
            error_count=0,
        )
    return IntradayStatusResponse(
        enabled=enabled,
        session_phase=snapshot.session_phase,
        provider_used=snapshot.provider_used,
        as_of=snapshot.as_of,
        stale_seconds=snapshot.stale_seconds,
        ticker_count=len(snapshot.quotes),
        is_provisional=snapshot.is_provisional,
        error_count=snapshot.error_count,
    )


def _parse_symbol_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    seen: set[str] = set()
    ordered: list[str] = []
    for part in raw.split(","):
        sym = part.strip().upper()
        if sym and sym not in seen:
            seen.add(sym)
            ordered.append(sym)
    return ordered


_SEARCH_TOKEN_RE = re.compile(r"[\s&/,.\-()]+")


def _tokenize_search_words(value: str | None) -> list[str]:
    if not value:
        return []
    return [tok for tok in _SEARCH_TOKEN_RE.split(value.lower()) if tok]


def _matches_word_prefixes(words: list[str], query_tokens: list[str]) -> bool:
    if not query_tokens or not words:
        return False
    return all(any(word.startswith(token) for word in words) for token in query_tokens)


def _matches_search(quote: IntradayQuote, needle: str, query_tokens: list[str]) -> bool:
    if needle in quote.symbol.lower():
        return True
    if _matches_word_prefixes(_tokenize_search_words(quote.sector), query_tokens):
        return True
    return _matches_word_prefixes(_tokenize_search_words(quote.company_name), query_tokens)


def _sort_quotes(
    items: list[IntradayQuote],
    sort_by: BoardSortField,
    sort_dir: SortDirection,
) -> list[IntradayQuote]:
    reverse = sort_dir == "desc"
    if sort_by == "symbol":
        return sorted(items, key=lambda q: q.symbol, reverse=reverse)
    return sorted(
        items,
        key=lambda q: (getattr(q, sort_by), q.symbol),
        reverse=reverse,
    )


@router.get("/status", response_model=IntradayStatusResponse)
async def get_intraday_status(
    request: Request,
    response: Response,
) -> IntradayStatusResponse:
    """Return intraday engine enablement, session phase, freshness, and ticker count."""
    response.headers["Cache-Control"] = "no-store"
    poller = _resolve_poller(request)
    if poller is None:
        phase = classify_session_phase(to_ict(datetime.now(UTC)))
        return _status_from_snapshot(enabled=False, snapshot=None, fallback_phase=phase)

    snapshot = poller.get_snapshot()
    return _status_from_snapshot(
        enabled=True,
        snapshot=snapshot,
        fallback_phase=poller.current_phase(),
    )


@router.get("/board", response_model=IntradayBoardResponse)
async def get_intraday_board(
    request: Request,
    response: Response,
    symbols: Annotated[str | None, Query(description="Comma-separated ticker symbols")] = None,
    sector: Annotated[str | None, Query(description="Filter by exact sector name")] = None,
    exchange: Annotated[
        str | None, Query(description="Filter by exchange (HOSE, HNX, UPCoM)")
    ] = None,
    search: Annotated[
        str | None,
        Query(description="Case-insensitive symbol substring or word-prefix company/sector search"),
    ] = None,
    sort_by: Annotated[BoardSortField, Query()] = "total_value",
    sort_dir: Annotated[SortDirection, Query()] = "desc",
) -> IntradayBoardResponse:
    """Return the filtered/sorted 499-ticker live board and pre-aggregated analytics blocks."""
    response.headers["Cache-Control"] = "no-store"
    poller = _require_poller(request)
    snapshot = await poller.ensure_fresh()
    if snapshot is None:
        return IntradayBoardResponse(
            session_phase=poller.current_phase(),
            blocks=IntradayAnalyticsBlocks(),
        )

    all_quotes = list(snapshot.quotes.values())
    filtered = all_quotes

    symbol_list = _parse_symbol_csv(symbols)
    if symbol_list:
        allowed = set(symbol_list)
        filtered = [q for q in filtered if q.symbol in allowed]

    if sector and sector.strip():
        target_sector = sector.strip().lower()
        filtered = [q for q in filtered if (q.sector or "").lower() == target_sector]

    if exchange and exchange.strip():
        target_exchange = exchange.strip().upper()
        filtered = [q for q in filtered if q.exchange.upper() == target_exchange]

    search_needle = search.strip().lower() if search and search.strip() else ""
    if search_needle:
        query_tokens = [tok for tok in search_needle.split() if tok]
        filtered = [
            q for q in filtered if _matches_search(q, search_needle, query_tokens)
        ]

    sorted_items = _sort_quotes(filtered, sort_by, sort_dir)
    if search_needle:
        exact_matches = [q for q in sorted_items if q.symbol.lower() == search_needle]
        if exact_matches:
            other_matches = [q for q in sorted_items if q.symbol.lower() != search_needle]
            sorted_items = exact_matches + other_matches

    return IntradayBoardResponse(
        as_of=snapshot.as_of,
        session_phase=snapshot.session_phase,
        provider_used=snapshot.provider_used,
        is_provisional=snapshot.is_provisional,
        stale_seconds=snapshot.stale_seconds,
        total_count=len(all_quotes),
        filtered_count=len(sorted_items),
        items=sorted_items,
        indices=snapshot.indices,
        blocks=snapshot.blocks,
    )


@router.get("/quotes", response_model=IntradayQuotesResponse)
async def get_intraday_quotes(
    request: Request,
    response: Response,
    symbols: Annotated[str, Query(min_length=1, description="Comma-separated ticker symbols")],
) -> IntradayQuotesResponse:
    """Return a lightweight quote subset for the requested comma-separated ``symbols``."""
    response.headers["Cache-Control"] = "no-store"
    poller = _require_poller(request)
    requested = _parse_symbol_csv(symbols)
    if not requested:
        raise HTTPException(status_code=422, detail="At least one valid symbol is required.")

    snapshot = await poller.ensure_fresh()
    if snapshot is None:
        return IntradayQuotesResponse(
            session_phase=poller.current_phase(),
            quotes={},
            missing=requested,
        )

    found: dict[str, IntradayQuote] = {}
    missing: list[str] = []
    for sym in requested:
        quote = snapshot.quotes.get(sym)
        if quote is not None:
            found[sym] = quote
        else:
            missing.append(sym)

    return IntradayQuotesResponse(
        as_of=snapshot.as_of,
        session_phase=snapshot.session_phase,
        provider_used=snapshot.provider_used,
        is_provisional=snapshot.is_provisional,
        stale_seconds=snapshot.stale_seconds,
        quotes=found,
        missing=missing,
    )


@router.get("/bars/{symbol}", response_model=IntradayBarsResponse)
async def get_intraday_bars(
    symbol: TickerSymbol,
    request: Request,
    response: Response,
) -> IntradayBarsResponse:
    """Return current-session 1-minute OHLCV bars for ``symbol``."""
    response.headers["Cache-Control"] = "no-store"
    poller = _require_poller(request)
    snapshot = await poller.ensure_fresh()
    bars = poller.get_bars(symbol)
    return IntradayBarsResponse(
        symbol=symbol,
        session_phase=snapshot.session_phase if snapshot is not None else poller.current_phase(),
        as_of=snapshot.as_of if snapshot is not None else None,
        bars=bars,
    )


@router.post("/refresh", response_model=IntradayRefreshResponse)
async def post_intraday_refresh(
    request: Request,
    response: Response,
) -> IntradayRefreshResponse:
    """Trigger a coalesced manual refresh (enforcing minimum 3s cooldown)."""
    response.headers["Cache-Control"] = "no-store"
    poller = _require_poller(request)
    snapshot, refreshed, remaining = await poller.manual_refresh()
    return IntradayRefreshResponse(
        refreshed=refreshed,
        cooldown_remaining_seconds=remaining,
        status=_status_from_snapshot(
            enabled=True,
            snapshot=snapshot,
            fallback_phase=poller.current_phase(),
        ),
    )


__all__ = [
    "IntradayBarsResponse",
    "IntradayBoardResponse",
    "IntradayQuotesResponse",
    "IntradayRefreshResponse",
    "IntradayStatusResponse",
    "build_default_intraday_poller",
    "router",
]
