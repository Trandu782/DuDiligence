"""Market-wide treemap heatmap payload builder (Top 100 Market Cap & VN30)."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session, sessionmaker

from data.db.base import session_scope
from data.v2.analytics.schemas import UniverseRow
from data.v2.analytics.universe_reader import load_universe_snapshot
from data.v2.schemas import AdjustedOHLCV
from data.v2.store import V2Store

HeatmapTimeframe = Literal["1D", "1W", "1M", "YTD", "CUSTOM"]
HeatmapUniverse = Literal["top100", "vn30"]

_CACHE_MAXSIZE = 32


class HeatmapTickerItem(BaseModel):
    """One ticker tile in the market-wide sector heatmap."""

    model_config = ConfigDict(frozen=True)

    ticker: str
    exchange: str
    sector: str
    company_name: str | None = None
    market_cap: float
    close_price: float | None = None
    change_percent: float | None = None
    volume: float | None = None
    value: float | None = None


class MarketHeatmapPayload(BaseModel):
    """Market-wide heatmap payload grouped client-side by ICB sector."""

    model_config = ConfigDict(frozen=True)

    universe: HeatmapUniverse
    timeframe: HeatmapTimeframe
    data_as_of: date
    window_start: date
    window_end: date
    items: list[HeatmapTickerItem] = Field(default_factory=list)
    served_from_cache: bool = False
    elapsed_ms: float = 0.0


@dataclass(frozen=True)
class _HeatmapCacheEntry:
    namespace: Hashable
    data_as_of: date
    payload: MarketHeatmapPayload


_heatmap_cache: OrderedDict[tuple[Hashable, ...], _HeatmapCacheEntry] = OrderedDict()
_heatmap_lock = threading.Lock()


def clear_heatmap_cache() -> None:
    """Drop every cached market heatmap payload (used by tests)."""
    with _heatmap_lock:
        _heatmap_cache.clear()


def _session_namespace(session_factory: sessionmaker[Session]) -> tuple[str, ...]:
    explicit = getattr(session_factory, "cache_key", None)
    if explicit is not None:
        if isinstance(explicit, tuple):
            return tuple(str(part) for part in explicit)
        return (str(explicit),)
    kw = getattr(session_factory, "kw", None)
    bind = kw.get("bind") if isinstance(kw, Mapping) else None
    url = str(getattr(bind, "url", "")) if bind is not None else ""
    return (url or str(id(session_factory)),)


def _select_candidates(
    rows: list[UniverseRow], universe: HeatmapUniverse
) -> list[tuple[UniverseRow, float]]:
    if universe == "vn30":
        selected = [
            (
                row,
                float(row.market_cap)
                if row.market_cap is not None and row.market_cap > 0
                else 1.0,
            )
            for row in rows
            if "VN30" in row.index_memberships
        ]
        selected.sort(key=lambda pair: (-pair[1], pair[0].ticker))
        return selected

    selected = [
        (row, float(row.market_cap))
        for row in rows
        if row.market_cap is not None and row.market_cap > 0
    ]
    selected.sort(key=lambda pair: (-pair[1], pair[0].ticker))
    return selected[:100]


def _resolve_dates(
    timeframe: HeatmapTimeframe,
    latest: date,
    custom_start: date | None,
    custom_end: date | None,
) -> tuple[date, date, date, date, date | None]:
    """Return ``(window_start, window_end, fetch_start, fetch_end, target_base)``."""
    if timeframe == "CUSTOM":
        if custom_start is None or custom_end is None:
            raise ValueError("CUSTOM timeframe requires both custom_start and custom_end")
        if custom_start > custom_end:
            raise ValueError("custom_start must not be after custom_end")
        return custom_start, custom_end, custom_start, custom_end, None
    if timeframe == "1D":
        return latest, latest, latest - timedelta(days=14), latest, None
    if timeframe == "1W":
        target = latest - timedelta(days=7)
        return target, latest, target - timedelta(days=14), latest, target
    if timeframe == "1M":
        target = latest - timedelta(days=30)
        return target, latest, target - timedelta(days=14), latest, target
    if timeframe == "YTD":
        target = date(latest.year - 1, 12, 31)
        return (
            date(latest.year, 1, 1),
            latest,
            date(latest.year - 1, 12, 1),
            latest,
            target,
        )
    raise ValueError(f"unknown heatmap timeframe {timeframe!r}")


def _compute_ticker_metrics(
    bars: list[AdjustedOHLCV],
    timeframe: HeatmapTimeframe,
    target_base: date | None,
) -> tuple[AdjustedOHLCV | None, float | None]:
    """Return ``(end_bar, change_percent)`` using adjusted closes for returns."""
    if not bars:
        return None, None
    end_bar = bars[-1]
    if timeframe == "1D":
        if len(bars) < 2:
            return end_bar, None
        base_bar = bars[-2]
    elif timeframe == "CUSTOM":
        if len(bars) < 2:
            return end_bar, None
        base_bar = bars[0]
    else:
        if len(bars) < 2:
            return end_bar, None
        assert target_base is not None
        on_or_before = [bar for bar in bars if bar.date <= target_base]
        base_bar = on_or_before[-1] if on_or_before else bars[0]
        if base_bar.date >= end_bar.date:
            return end_bar, None

    if base_bar.close <= 0:
        return end_bar, None
    return end_bar, (end_bar.close / base_bar.close - 1.0) * 100.0


class MarketHeatmapService:
    """Build market-wide treemap heatmap payloads from the stored V2 tables."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def build(
        self,
        universe: HeatmapUniverse = "top100",
        timeframe: HeatmapTimeframe = "1D",
        custom_start: date | None = None,
        custom_end: date | None = None,
    ) -> MarketHeatmapPayload:
        """Build a fresh heatmap payload (uncached)."""
        if timeframe == "CUSTOM":
            if custom_start is None or custom_end is None:
                raise ValueError("CUSTOM timeframe requires both custom_start and custom_end")
            if custom_start > custom_end:
                raise ValueError("custom_start must not be after custom_end")

        snapshot = load_universe_snapshot(
            self._session_factory, include_price_bases=False
        )
        latest = snapshot.latest_price_date
        if latest is None:
            raise ValueError("no stored price data to build market heatmap")

        window_start, window_end, fetch_start, fetch_end, target_base = _resolve_dates(
            timeframe, latest, custom_start, custom_end
        )
        candidates = _select_candidates(snapshot.rows, universe)
        tickers = [row.ticker for row, _ in candidates]
        if not tickers:
            return MarketHeatmapPayload(
                universe=universe,
                timeframe=timeframe,
                data_as_of=latest,
                window_start=window_start,
                window_end=window_end,
                items=[],
            )

        with session_scope(self._session_factory) as session:
            bars_by_ticker = V2Store(session).get_prices_slim_batch(
                tickers, start=fetch_start, end=fetch_end, include_volume=True
            )

        items: list[HeatmapTickerItem] = []
        for row, cap in candidates:
            bars = bars_by_ticker.get(row.ticker.upper(), [])
            end_bar, change_pct = _compute_ticker_metrics(bars, timeframe, target_base)
            close_price: float | None = None
            volume: float | None = None
            value: float | None = None
            if end_bar is not None:
                close_price = (
                    end_bar.close_raw if end_bar.close_raw is not None else end_bar.close
                )
                volume = float(end_bar.volume) if end_bar.volume is not None else None
                value = end_bar.value
            company_name = row.name.strip() or None if row.name else None
            items.append(
                HeatmapTickerItem(
                    ticker=row.ticker,
                    exchange=row.exchange,
                    sector=row.sector or "Other",
                    company_name=company_name,
                    market_cap=cap,
                    close_price=close_price,
                    change_percent=change_pct,
                    volume=volume,
                    value=value,
                )
            )

        return MarketHeatmapPayload(
            universe=universe,
            timeframe=timeframe,
            data_as_of=latest,
            window_start=window_start,
            window_end=window_end,
            items=items,
        )

    def build_cached(
        self,
        universe: HeatmapUniverse = "top100",
        timeframe: HeatmapTimeframe = "1D",
        custom_start: date | None = None,
        custom_end: date | None = None,
    ) -> MarketHeatmapPayload:
        """Return a snapshot-stamped cached heatmap payload."""
        if timeframe == "CUSTOM":
            if custom_start is None or custom_end is None:
                raise ValueError("CUSTOM timeframe requires both custom_start and custom_end")
            if custom_start > custom_end:
                raise ValueError("custom_start must not be after custom_end")

        with session_scope(self._session_factory) as session:
            latest = V2Store(session).overall_latest_price_date()
        if latest is None:
            raise ValueError("no stored price data to build market heatmap")

        namespace = _session_namespace(self._session_factory)
        key = (
            namespace,
            universe,
            timeframe,
            custom_start if timeframe == "CUSTOM" else None,
            custom_end if timeframe == "CUSTOM" else None,
        )
        with _heatmap_lock:
            entry = _heatmap_cache.get(key)
            if entry is not None and entry.namespace == namespace and entry.data_as_of == latest:
                _heatmap_cache.move_to_end(key)
                return entry.payload.model_copy(
                    update={"served_from_cache": True, "elapsed_ms": 0.0}
                )

        started = perf_counter()
        payload = self.build(
            universe=universe,
            timeframe=timeframe,
            custom_start=custom_start,
            custom_end=custom_end,
        )
        elapsed_ms = (perf_counter() - started) * 1000.0

        with _heatmap_lock:
            _heatmap_cache[key] = _HeatmapCacheEntry(
                namespace=namespace, data_as_of=payload.data_as_of, payload=payload
            )
            _heatmap_cache.move_to_end(key)
            while len(_heatmap_cache) > _CACHE_MAXSIZE:
                _heatmap_cache.popitem(last=False)

        return payload.model_copy(
            update={"served_from_cache": False, "elapsed_ms": elapsed_ms}
        )


__all__ = [
    "HeatmapTickerItem",
    "HeatmapTimeframe",
    "HeatmapUniverse",
    "MarketHeatmapPayload",
    "MarketHeatmapService",
    "clear_heatmap_cache",
]
