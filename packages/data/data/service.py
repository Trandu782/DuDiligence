"""Read-side service used by the API.

``DataService`` reads cached data from the repositories, triggers a bounded
on-demand backfill when a requested symbol has never been stored, and runs the
quality checks. It never loops over providers itself - the sync service and
failover chain already own that - so the API layer stays thin.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from core.market_rules import DEFAULT_MARKET_RULES
from data.benchmarks import BENCHMARK_BY_CODE
from data.calendar import last_trading_day, trading_days_between
from data.db.base import session_scope
from data.db.repositories import SqlIndexRepository
from data.errors import AllProvidersFailedError, DataError
from data.fallback import FallbackProvider
from data.models import (
    DataFreshness,
    PriceBar,
    PriceSeries,
    ProviderStatus,
    QualityFinding,
    QualityReport,
    SymbolInfo,
)
from data.quality import run_quality_checks
from data.seed import SEED_SOURCE, seed_constituents, seed_symbols
from data.settings import DataSettings
from data.v2.precompute_schemas import TickerRecord
from data.v2.schemas import AdjustedOHLCV
from data.v2.store import V2Store

#: Board-level indices whose membership is derived from ``v2_ticker_master.exchange``.
_BOARD_INDEX_EXCHANGE: dict[str, str] = {
    "VNINDEX": "HOSE",
    "HNXINDEX": "HNX",
    "UPCOMINDEX": "UPCOM",
}

#: Per-process TTL cache defaults for in-memory live provider fallbacks (Option B).
_LIVE_FALLBACK_TTL_SECONDS = 300.0
_LIVE_FALLBACK_ERROR_TTL_SECONDS = 60.0
_LIVE_FALLBACK_MAX_ENTRIES = 256
_LIVE_FALLBACK_MAX_WORKERS = 4
_LIVE_FALLBACK_BATCH_TIMEOUT_SECONDS = 8.0


def _ticker_to_symbol_info(record: TickerRecord) -> SymbolInfo:
    return SymbolInfo(
        code=record.ticker,
        exchange=record.exchange,
        name=record.name,
        type=record.security_type,
        source=record.source,
    )


class DataService:
    """Serve cached data and run on-demand backfills for the API."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        fallback: FallbackProvider,
        settings: DataSettings,
        today_provider: Callable[[], date] | None = None,
        read_only: bool = False,
        monotonic: Callable[[], float] | None = None,
        live_fallback_ttl_seconds: float = _LIVE_FALLBACK_TTL_SECONDS,
        live_fallback_timeout_seconds: float = _LIVE_FALLBACK_BATCH_TIMEOUT_SECONDS,
    ) -> None:
        self._session_factory = session_factory
        self._fallback = fallback
        self._settings = settings
        self._today: Callable[[], date] = today_provider or date.today
        self._read_only = read_only
        self._monotonic: Callable[[], float] = monotonic or time.monotonic
        self._live_fallback_ttl_seconds = max(0.0, live_fallback_ttl_seconds)
        self._live_fallback_timeout_seconds = max(0.1, live_fallback_timeout_seconds)
        self._symbol_cache: dict[str, SymbolInfo] = {}
        self._v2_price_cache: dict[tuple[str, date, date], tuple[PriceSeries, bool]] = {}
        self._v2_cache_stamp: tuple[date | None, date] | None = None
        self._live_fallback_cache: dict[tuple[str, date, date], tuple[float, PriceSeries]] = {}
        self._live_fallback_lock = threading.Lock()

    def clear_caches(self) -> None:
        """Clear in-memory symbol, V2 price, and live-fallback caches."""
        self._symbol_cache.clear()
        self._v2_price_cache.clear()
        self._v2_cache_stamp = None
        with self._live_fallback_lock:
            self._live_fallback_cache.clear()

    @property
    def today(self) -> date:
        """Return the injectable "today" shared with staleness and freshness checks."""
        return self._today()

    def list_symbols(self, exchange: str | None = None) -> list[SymbolInfo]:
        """Return stored symbols from ``v2_ticker_master``, seeding once on an empty DB.

        Ticker search must not depend on a prior precompute run on a fresh local DB,
        so an empty writable ``v2_ticker_master`` falls back to the built-in seed
        snapshot without touching V1 ``symbols``.
        """
        with session_scope(self._session_factory) as session:
            store = V2Store(session)
            empty = store.count_ticker_master() == 0
            records = store.list_ticker_master(exchange=exchange)
        if empty and not self._read_only:
            seeded = [
                TickerRecord(
                    ticker=info.code,
                    exchange=info.exchange,
                    name=info.name,
                    security_type=info.type,
                    source=info.source,
                    data_as_of=self._today(),
                )
                for info in seed_symbols()
            ]
            with session_scope(self._session_factory) as session:
                store = V2Store(session)
                store.upsert_ticker_master(seeded)
                records = store.list_ticker_master(exchange=exchange)
        return [_ticker_to_symbol_info(record) for record in records]

    def get_symbol(self, code: str) -> SymbolInfo | None:
        """Return the stored metadata for ``code`` from ``v2_ticker_master`` (or ``None``)."""
        key = code.strip().upper()
        if key in self._symbol_cache:
            return self._symbol_cache[key]
        with session_scope(self._session_factory) as session:
            record = V2Store(session).get_ticker_master(key)
        info = _ticker_to_symbol_info(record) if record is not None else None
        if info is not None:
            self._symbol_cache[key] = info
        return info

    def get_symbols_batch(self, codes: Sequence[str]) -> dict[str, SymbolInfo]:
        """Return stored symbol metadata for ``codes`` using cache + one batch query."""
        unique = list(dict.fromkeys(c.strip().upper() for c in codes if c.strip()))
        result: dict[str, SymbolInfo] = {}
        missing: list[str] = []
        for code in unique:
            cached = self._symbol_cache.get(code)
            if cached is not None:
                result[code] = cached
            else:
                missing.append(code)
        if missing:
            with session_scope(self._session_factory) as session:
                records = V2Store(session).get_ticker_master_batch(missing)
            fetched = {
                ticker: _ticker_to_symbol_info(record)
                for ticker, record in records.items()
            }
            self._symbol_cache.update(fetched)
            result.update(fetched)
        return result

    def get_sectors_batch(self, codes: Sequence[str]) -> dict[str, str]:
        """Return the stored ICB level-2 sector per ticker (a gap is omitted).

        Reads ``v2_sector_map`` - the table the Sector tab already uses - so the
        optimizer resolves real sectors on every configured DB backend (SQLite,
        Postgres, the Cloudflare R2 snapshot and Supabase) instead of relying on a
        caller-supplied map. Tickers are de-duplicated and upper-cased; a ticker
        without a stored sector is absent from the result.
        """
        unique = list(dict.fromkeys(code.strip().upper() for code in codes if code.strip()))
        if not unique:
            return {}
        with session_scope(self._session_factory) as session:
            return V2Store(session).get_sectors_batch(unique)

    def get_index_constituents(self, index_code: str) -> list[str]:
        """Return an index's members from V2 tables, falling back to seed when empty.

        Board-level indices (``VNINDEX``, ``HNXINDEX``, ``UPCOMINDEX``) are derived
        from ``v2_ticker_master.exchange``. Curated indices (``VN30``, ``VN100``)
        read ``v2_index_membership`` and fall back to :func:`seed_constituents` on
        an empty writable database.
        """
        code = index_code.strip().upper()
        board_exchange = _BOARD_INDEX_EXCHANGE.get(code)
        if board_exchange is not None:
            with session_scope(self._session_factory) as session:
                return [
                    record.ticker
                    for record in V2Store(session).list_ticker_master(
                        exchange=board_exchange
                    )
                ]
        with session_scope(self._session_factory) as session:
            members = V2Store(session).get_membership(code)
        if not members and not self._read_only:
            seeded = seed_constituents(code)
            if seeded:
                with session_scope(self._session_factory) as session:
                    store = V2Store(session)
                    store.replace_membership(
                        code,
                        seeded,
                        as_of=self._today(),
                        source=SEED_SOURCE,
                    )
                    members = store.get_membership(code)
        return members

    def provider_status(self) -> list[ProviderStatus]:
        """Return the latest health of every provider in the failover chain."""
        return self._fallback.statuses()

    def data_freshness(self) -> DataFreshness:
        """Return the latest stored V2 price date, its source, and provider health."""
        with session_scope(self._session_factory) as session:
            store = V2Store(session)
            latest = store.overall_latest_price_date()
            v2_source = store.latest_source()
        statuses = self._fallback.statuses()
        healthy = [status for status in statuses if status.healthy]
        primary = (
            v2_source or (healthy[0].id if healthy else None)
            if latest is not None
            else (healthy[0].id if healthy else None)
        )
        return DataFreshness(
            latest_date=latest,
            primary=primary,
            stale=self._is_stale(latest, self._today()) if latest is not None else False,
            providers=statuses,
        )

    def overall_latest_price_date(self) -> date | None:
        """Return the freshest stored V2 price date, or ``None`` when empty."""
        with session_scope(self._session_factory) as session:
            return V2Store(session).overall_latest_price_date()

    def get_prices(
        self,
        symbol: str,
        *,
        start: date | None = None,
        end: date | None = None,
        ensure: bool = True,
    ) -> PriceSeries:
        """Return daily prices from ``v2_daily_prices``, with in-memory provider fallback.

        Never reads from or writes to V1 ``prices_daily``; works identically on
        read-only snapshots (Cloudflare R2) and writable databases.
        """
        code = symbol.strip().upper()
        today = self._today()
        range_end = end or today
        range_start = start or (range_end - timedelta(days=self._settings.on_demand_history_days))
        with session_scope(self._session_factory) as session:
            bars = V2Store(session).get_prices(code, range_start, range_end)
        if bars:
            return self._price_series_from_v2(code, bars, today)
        if ensure:
            return self._fetch_live_fallback_series(code, range_start, range_end, today)
        return PriceSeries(
            symbol=code,
            source=None,
            stale=False,
            status="missing",
            warnings=[
                f"no cached bars between {range_start.isoformat()} and {range_end.isoformat()}"
            ],
            rows=[],
        )

    def get_prices_preferring_v2_spot_batch(
        self,
        symbols: Sequence[str],
        *,
        start: date | None = None,
        end: date | None = None,
        recent_days: int | None = None,
    ) -> dict[str, PriceSeries]:
        """Return prices preferring V2 **spot** (raw) closes in batch, else live fallback.

        First queries ``v2_daily_prices`` in one batch. Any symbol missing from V2
        (e.g. illiquid tail tickers skipped by V2 pre-screen) is fetched on demand
        from the failover provider chain purely in memory with a per-process TTL
        cache and bounded concurrency/timeout — zero DB writes, safe under
        ``read_only=True``.
        """
        codes = list(
            dict.fromkeys(symbol.strip().upper() for symbol in symbols if symbol.strip())
        )
        if not codes:
            return {}
        today = self._today()
        range_end = end or today
        lookback = recent_days if recent_days is not None else self._settings.on_demand_history_days
        range_start = start or (range_end - timedelta(days=lookback))
        with session_scope(self._session_factory) as session:
            store = V2Store(session)
            bars_by_code = store.get_prices_batch(codes, range_start, range_end)
            if recent_days is not None and start is None:
                for code in codes:
                    if code not in bars_by_code:
                        latest = store.latest_price_date(code)
                        if latest is not None:
                            bars_by_code[code] = store.get_prices(
                                code, latest - timedelta(days=recent_days), latest
                            )
        result: dict[str, PriceSeries] = {}
        missing_codes: list[str] = []
        for code in codes:
            bars = bars_by_code.get(code)
            if bars:
                result[code] = self._price_series_from_v2(code, bars, today)
            else:
                missing_codes.append(code)
        if missing_codes:
            result.update(
                self._fetch_live_fallback_batch(missing_codes, range_start, range_end, today)
            )
        return result

    def get_prices_v2(
        self,
        symbol: str,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> PriceSeries:
        """Return prices from the V2 store **only** (no V1 fallback).

        The Optimize, P&L and Risk routes call this so every price, return and
        valuation query resolves from the unified V2 dataset (``v2_daily_prices``).
        A ticker without V2 bars returns an empty series with ``status="missing"``
        and an explicit warning, so the caller surfaces a data-availability problem
        instead of silently using a stale V1 series. Staleness uses the same
        calendar/tolerance rule as the V1 path.
        """
        code = symbol.upper()
        today = self._today()
        range_end = end or today
        range_start = start or (range_end - timedelta(days=self._settings.on_demand_history_days))
        with session_scope(self._session_factory) as session:
            bars = V2Store(session).get_prices(code, range_start, range_end)
        if not bars:
            return PriceSeries(
                symbol=code,
                source=None,
                stale=False,
                status="missing",
                warnings=[
                    f"no V2 price data for {code}; run the V2 precompute/backfill "
                    "(V1 prices are not used for this calculation)"
                ],
                rows=[],
            )
        return self._price_series_from_v2(code, bars, today)

    def get_prices_v2_batch(
        self,
        symbols: Sequence[str],
        *,
        start: date | None = None,
        end: date | None = None,
        include_volume: bool = False,
    ) -> dict[str, PriceSeries]:
        """Return V2-only :class:`PriceSeries` keyed by upper-cased ticker in one query."""
        codes = list(
            dict.fromkeys(
                symbol.strip().upper() for symbol in symbols if symbol.strip()
            )
        )
        if not codes:
            return {}
        today = self._today()
        range_end = end or today
        range_start = start or (
            range_end - timedelta(days=self._settings.on_demand_history_days)
        )
        result: dict[str, PriceSeries] = {}
        with session_scope(self._session_factory) as session:
            store = V2Store(session)
            data_as_of = store.overall_latest_price_date()
            stamp = (data_as_of, today)
            if self._v2_cache_stamp != stamp:
                self._v2_price_cache.clear()
                self._v2_cache_stamp = stamp

            missing: list[str] = []
            for code in codes:
                cached = self._v2_price_cache.get((code, range_start, range_end))
                if cached is not None and (not include_volume or cached[1]):
                    result[code] = cached[0]
                else:
                    missing.append(code)

            bars_by_code = (
                store.get_prices_slim_batch(
                    missing, range_start, range_end, include_volume=include_volume
                )
                if missing
                else {}
            )

        if missing and data_as_of is not None and len(self._v2_price_cache) > 500:
            self._v2_price_cache.clear()

        for code in missing:
            bars = bars_by_code.get(code)
            if not bars:
                series = PriceSeries(
                    symbol=code,
                    source=None,
                    stale=False,
                    status="missing",
                    warnings=[
                        f"no V2 price data for {code}; run the V2 precompute/backfill "
                        "(V1 prices are not used for this calculation)"
                    ],
                    rows=[],
                )
            else:
                series = self._price_series_from_v2(code, bars, today)
            result[code] = series
            if data_as_of is not None:
                self._v2_price_cache[(code, range_start, range_end)] = (
                    series,
                    include_volume,
                )
        return result

    def _price_series_from_v2(
        self, code: str, bars: list[AdjustedOHLCV], today: date, *, status: str = "ok"
    ) -> PriceSeries:
        """Build a :class:`PriceSeries` from stored V2 bars.

        ``PriceBar.close`` is the raw/spot close (``close_raw`` when the provider
        published one, else the adjusted close — the anonymous providers here publish
        both and ``close_raw`` mirrors the reported close). ``PriceBar.adj_close``
        carries the V2 adjusted close so the returns path stays corporate-action-aware.
        Staleness uses the same calendar/tolerance rule as the V1 path.
        """
        warnings: list[str] = []
        latest = bars[-1].date
        stale = self._is_stale(latest, today)
        if stale:
            warnings.append("data may be stale: latest bar is older than the last trading day")
        rows = [
            PriceBar(
                date=bar.date,
                open=bar.open,
                high=bar.high,
                low=bar.low,
                close=(
                    bar.close_raw
                    if bar.close_raw is not None and bar.close_raw > 0.0
                    else bar.close
                ),
                adj_close=bar.close,
                volume=bar.volume,
                value=bar.value,
                source=bar.source,
            )
            for bar in bars
        ]
        return PriceSeries(
            symbol=code,
            source=rows[-1].source if rows else None,
            stale=stale,
            status=status,
            warnings=warnings,
            rows=rows,
        )

    def get_index_prices(
        self,
        index_code: str,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> PriceSeries:
        """Return cached benchmark prices, syncing the index on first request."""
        code = index_code.upper()
        today = self._today()
        range_end = end or today
        range_start = start or (range_end - timedelta(days=self._settings.on_demand_history_days))
        status = "ok"
        warnings: list[str] = []
        # Mirror get_prices: extend the index backwards only for an explicit
        # ``start``; otherwise just ensure the index exists.
        needs_sync = (
            not self._index_covers_since(code, start)
            if start is not None
            else not self._has_index(code)
        )
        if needs_sync and not self._read_only:
            benchmark = BENCHMARK_BY_CODE.get(code)
            if benchmark is not None and not self._ensure_index_prices(
                benchmark.code, start=start, today=today
            ):
                status = "queued"
                warnings.append("queued for next sync: providers unavailable")
        with session_scope(self._session_factory) as session:
            indices = SqlIndexRepository(session)
            rows = indices.get_range(code, range_start, range_end)
            latest = indices.latest_date(code)
        stale = self._is_stale(latest, today)
        if stale:
            warnings.append("data may be stale: latest bar is older than the last trading day")
        return PriceSeries(
            symbol=code,
            source=rows[-1].source if rows else None,
            stale=stale,
            status=status,
            warnings=warnings,
            rows=rows,
        )

    def get_quality(self, symbol: str) -> QualityReport:
        """Run every quality check over the symbol's stored V2 series (or live fallback)."""
        code = symbol.strip().upper()
        today = self._today()
        with session_scope(self._session_factory) as session:
            store = V2Store(session)
            record = store.get_ticker_master(code)
            v2_bars = store.get_prices(code)
        exchange = (record.exchange if record is not None else "HOSE") or "HOSE"
        if exchange == "UNKNOWN":
            exchange = "HOSE"
        if v2_bars:
            bars = self._price_series_from_v2(code, v2_bars, today).rows
        else:
            range_start = today - timedelta(days=self._settings.on_demand_history_days)
            bars = self._fetch_live_fallback_series(code, range_start, today, today).rows
        if not bars:
            return QualityReport(
                symbol=code,
                ok=False,
                checked_at=datetime.now(UTC),
                checks_run=[],
                findings=[
                    QualityFinding(
                        check="data",
                        severity="error",
                        message="no price data available; run V2 precompute or check providers",
                    )
                ],
            )
        return run_quality_checks(
            code, bars, exchange=exchange, rules=DEFAULT_MARKET_RULES, as_of=today
        )

    # -- helpers ------------------------------------------------------------
    def _get_live_cached(self, key: tuple[str, date, date]) -> PriceSeries | None:
        now = self._monotonic()
        with self._live_fallback_lock:
            entry = self._live_fallback_cache.get(key)
            if entry is None:
                return None
            expires_at, series = entry
            if now >= expires_at:
                self._live_fallback_cache.pop(key, None)
                return None
            return series

    def _put_live_cached(
        self, key: tuple[str, date, date], series: PriceSeries, *, ttl: float
    ) -> None:
        if ttl <= 0.0:
            return
        expires_at = self._monotonic() + ttl
        with self._live_fallback_lock:
            if len(self._live_fallback_cache) >= _LIVE_FALLBACK_MAX_ENTRIES:
                now = self._monotonic()
                expired = [k for k, (exp, _) in self._live_fallback_cache.items() if now >= exp]
                for k in expired:
                    self._live_fallback_cache.pop(k, None)
                if len(self._live_fallback_cache) >= _LIVE_FALLBACK_MAX_ENTRIES:
                    oldest = min(
                        self._live_fallback_cache,
                        key=lambda k: self._live_fallback_cache[k][0],
                    )
                    self._live_fallback_cache.pop(oldest, None)
            self._live_fallback_cache[key] = (expires_at, series)

    def _fetch_live_fallback_series(
        self, code: str, start: date, end: date, today: date
    ) -> PriceSeries:
        """Fetch daily bars from the live failover chain purely in memory (with TTL cache)."""
        key = (code, start, end)
        cached = self._get_live_cached(key)
        if cached is not None:
            return cached
        try:
            outcome = self._fallback.get_daily_prices(code, start, end)
        except (AllProvidersFailedError, DataError) as exc:
            series = PriceSeries(
                symbol=code,
                source=None,
                stale=False,
                status="missing",
                warnings=[f"live provider fallback unavailable for {code}: {exc}"],
                rows=[],
            )
            self._put_live_cached(
                key,
                series,
                ttl=min(self._live_fallback_ttl_seconds, _LIVE_FALLBACK_ERROR_TTL_SECONDS),
            )
            return series
        rows = sorted(
            (bar for bar in outcome.value if start <= bar.date <= end),
            key=lambda bar: bar.date,
        )
        warnings: list[str] = []
        if not rows:
            series = PriceSeries(
                symbol=code,
                source=outcome.provider,
                stale=False,
                status="missing",
                warnings=[
                    f"no live bars for {code} between {start.isoformat()} and {end.isoformat()}"
                ],
                rows=[],
            )
        else:
            stale = self._is_stale(rows[-1].date, today)
            if stale:
                warnings.append(
                    "data may be stale: latest bar is older than the last trading day"
                )
            series = PriceSeries(
                symbol=code,
                source=rows[-1].source or outcome.provider,
                stale=stale,
                status="ok",
                warnings=warnings,
                rows=rows,
            )
        self._put_live_cached(key, series, ttl=self._live_fallback_ttl_seconds)
        return series

    def _fetch_live_fallback_batch(
        self, codes: Sequence[str], start: date, end: date, today: date
    ) -> dict[str, PriceSeries]:
        """Fetch missing symbols from live providers with bounded concurrency and timeout."""
        result: dict[str, PriceSeries] = {}
        uncached: list[str] = []
        for code in codes:
            cached = self._get_live_cached((code, start, end))
            if cached is not None:
                result[code] = cached
            else:
                uncached.append(code)
        if not uncached:
            return result
        if len(uncached) == 1:
            code = uncached[0]
            result[code] = self._fetch_live_fallback_series(code, start, end, today)
            return result

        workers = min(_LIVE_FALLBACK_MAX_WORKERS, len(uncached))
        deadline = self._monotonic() + self._live_fallback_timeout_seconds
        executor = ThreadPoolExecutor(max_workers=workers)
        future_to_code: dict[Future[PriceSeries], str] = {
            executor.submit(self._fetch_live_fallback_series, code, start, end, today): code
            for code in uncached
        }
        try:
            pending: set[Future[PriceSeries]] = set(future_to_code)
            while pending:
                remaining = deadline - self._monotonic()
                if remaining <= 0.0:
                    break
                done, pending = wait(pending, timeout=remaining, return_when=FIRST_COMPLETED)
                if not done:
                    break
                for future in done:
                    code = future_to_code[future]
                    try:
                        result[code] = future.result()
                    except Exception as exc:  # pragma: no cover - defensive guard
                        result[code] = PriceSeries(
                            symbol=code,
                            source=None,
                            stale=False,
                            status="missing",
                            warnings=[f"live provider fallback failed for {code}: {exc}"],
                            rows=[],
                        )
            for future in pending:
                code = future_to_code[future]
                future.cancel()
                result[code] = PriceSeries(
                    symbol=code,
                    source=None,
                    stale=False,
                    status="missing",
                    warnings=[f"live provider fallback timed out for {code}"],
                    rows=[],
                )
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
        return result

    def _ensure_index_prices(
        self, index_code: str, *, start: date | None, today: date
    ) -> bool:
        """Fetch and store missing bars for ``index_code`` in ``indices_daily``."""
        with session_scope(self._session_factory) as session:
            indices = SqlIndexRepository(session)
            earliest = indices.earliest_date(index_code)
            latest = indices.latest_date(index_code)
        default_start = today - timedelta(days=self._settings.on_demand_history_days)
        if earliest is None or latest is None:
            fetch_start = start or default_start
            fetch_end = today
        elif start is not None and start < earliest:
            fetch_start = start
            fetch_end = today
        else:
            fetch_start = latest + timedelta(days=1)
            fetch_end = today
        if fetch_start > fetch_end:
            return True
        try:
            outcome = self._fallback.get_index_daily(index_code, fetch_start, fetch_end)
        except (AllProvidersFailedError, DataError):
            return False
        if outcome.value:
            with session_scope(self._session_factory) as session:
                SqlIndexRepository(session).upsert_many(index_code, outcome.value)
        return True

    def _has_index(self, code: str) -> bool:
        with session_scope(self._session_factory) as session:
            return SqlIndexRepository(session).count(code) > 0

    def _index_covers_since(self, code: str, start: date) -> bool:
        """Return ``True`` when stored index bars already begin on or before ``start``."""
        with session_scope(self._session_factory) as session:
            earliest = SqlIndexRepository(session).earliest_date(code)
        return earliest is not None and earliest <= start

    def _is_stale(self, latest: date | None, today: date) -> bool:
        if latest is None:
            return False
        holidays = DEFAULT_MARKET_RULES.trading_holidays
        last_open = last_trading_day(today, holidays)
        if latest >= last_open:
            return False
        missing = trading_days_between(latest + timedelta(days=1), last_open, holidays)
        return len(missing) > self._settings.stale_tolerance_days
