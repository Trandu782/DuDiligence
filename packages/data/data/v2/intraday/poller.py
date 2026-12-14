"""Session-aware asyncio background poller with serverless lazy-TTL fallback.

Design:
- Active ICT sessions (``09:00-11:30``, ``13:00-14:45``): poll every
  ``INTRADAY_POLL_INTERVAL_SECONDS``.
- Lunch break (``11:30-13:00``) and after-hours / weekends: perform one
  bootstrap fetch if the snapshot store is empty, then sleep until the next
  session open (cancellable cleanly on shutdown).
- Serverless fallback: incoming API requests call :meth:`ensure_fresh`, which
  uses a single coalesced ``asyncio.Lock`` so concurrent requests share one
  upstream batch call.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time as time_mod
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime

from core.market_rules import DEFAULT_MARKET_RULES
from data.v2.intraday.config import IntradaySettings
from data.v2.intraday.providers.failover import FailoverIntradayProvider
from data.v2.intraday.schemas import (
    IntradaySnapshot,
    MinuteBar,
    RawIntradayIndexQuote,
    SessionPhase,
)
from data.v2.intraday.snapshot_store import IntradaySnapshotStore
from data.v2.intraday.stream_pure import (
    classify_session_phase,
    is_active_session,
    record_poll_error,
    reduce_snapshot,
    seconds_until_next_session_open,
    to_ict,
)
from data.v2.intraday.symbol_set import UniverseSymbolSet

logger = logging.getLogger(__name__)

# Cap each sleep interval in the background loop so shutdown/clock changes respond promptly.
_MAX_SLEEP_CHUNK_SECONDS = 60.0


def _default_clock() -> datetime:
    return to_ict(datetime.now(UTC))


class IntradayPoller:
    """Manages background polling, coalesced lazy refresh, and manual refresh cooldown."""

    def __init__(
        self,
        *,
        settings: IntradaySettings,
        symbol_set_loader: Callable[[], UniverseSymbolSet],
        provider: FailoverIntradayProvider | None = None,
        store: IntradaySnapshotStore | None = None,
        clock: Callable[[], datetime] = _default_clock,
        monotonic: Callable[[], float] = time_mod.monotonic,
        holidays: Iterable[date] = DEFAULT_MARKET_RULES.trading_holidays,
    ) -> None:
        self._settings = settings
        self._symbol_set_loader = symbol_set_loader
        self._provider = provider or FailoverIntradayProvider.default(settings)
        self._store = store or IntradaySnapshotStore(
            max_bars_per_symbol=settings.max_bars_per_symbol
        )
        self._clock = clock
        self._monotonic = monotonic
        self._holidays: frozenset[date] = frozenset(holidays)

        self._symbol_set: UniverseSymbolSet | None = None
        self._fetch_lock = asyncio.Lock()
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._last_manual_refresh_at: float | None = None

    @property
    def settings(self) -> IntradaySettings:
        """Return the active :class:`IntradaySettings`."""
        return self._settings

    @property
    def store(self) -> IntradaySnapshotStore:
        """Return the underlying atomic snapshot store."""
        return self._store

    def current_phase(self) -> SessionPhase:
        """Return the current Vietnam exchange session phase."""
        return classify_session_phase(self._clock(), self._holidays)

    def get_snapshot(self) -> IntradaySnapshot | None:
        """Return the latest snapshot with up-to-date ``stale_seconds``."""
        return self._store.get_snapshot(self._clock())

    def get_bars(self, symbol: str) -> list[MinuteBar]:
        """Return current-session 1-minute bars for ``symbol``."""
        return self._store.get_bars(symbol)

    def _get_symbol_set(self) -> UniverseSymbolSet:
        if self._symbol_set is None:
            self._symbol_set = self._symbol_set_loader()
        return self._symbol_set

    async def refresh_once(self, *, force: bool = False) -> IntradaySnapshot:
        """Coalesced batch fetch + pure snapshot reduction + atomic store swap."""
        async with self._fetch_lock:
            now_ict = to_ict(self._clock())
            phase = classify_session_phase(now_ict, self._holidays)
            current = self._store.get_snapshot(now_ict)

            # Coalesce concurrent callers: if another coroutine just refreshed, reuse it.
            if (
                not force
                and current is not None
                and current.as_of is not None
                and current.stale_seconds < self._settings.poll_interval_seconds
            ):
                return current

            try:
                symbol_set = await asyncio.to_thread(self._get_symbol_set)
                if len(symbol_set) == 0:
                    raise RuntimeError("Universe symbol set is empty.")

                async def _fetch_indices_safe() -> list[RawIntradayIndexQuote] | None:
                    try:
                        _idx_provider, indices = await self._provider.fetch_indices()
                        return indices
                    except Exception as idx_exc:
                        logger.warning(
                            "Intraday index fetch failed (retaining last-known indices): %s",
                            idx_exc,
                        )
                        return None

                (provider_id, raw_quotes), raw_indices = await asyncio.gather(
                    self._provider.fetch_batch(
                        symbol_set.symbols,
                        exchanges=symbol_set.exchanges,
                    ),
                    _fetch_indices_safe(),
                )
                next_snapshot = reduce_snapshot(
                    prev_snapshot=current,
                    raw_quotes=raw_quotes,
                    symbol_set=symbol_set,
                    now_ict=now_ict,
                    session_phase=phase,
                    provider_used=provider_id,
                    raw_indices=raw_indices,
                )
                self._store.swap_snapshot(next_snapshot, update_bars=True)
                return next_snapshot
            except Exception as exc:
                logger.warning("Intraday poll cycle failed: %s", exc)
                err_snapshot = record_poll_error(current, now_ict, phase)
                self._store.swap_snapshot(err_snapshot, update_bars=False)
                return err_snapshot

    async def ensure_fresh(self) -> IntradaySnapshot | None:
        """Serverless-friendly lazy TTL refresh.

        - If the store has no snapshot yet (cold start), runs one bootstrap fetch.
        - During active sessions, refreshes when ``stale_seconds >= poll_interval_seconds``.
        - Outside active sessions, serves the cached bootstrap snapshot without polling.
        """
        now_ict = to_ict(self._clock())
        phase = classify_session_phase(now_ict, self._holidays)
        current = self._store.get_snapshot(now_ict)

        if current is None or current.as_of is None:
            return await self.refresh_once(force=True)

        if (
            is_active_session(phase)
            and current.stale_seconds >= self._settings.poll_interval_seconds
        ):
            return await self.refresh_once(force=False)

        if current.session_phase != phase:
            return current.model_copy(update={"session_phase": phase})
        return current

    async def manual_refresh(self) -> tuple[IntradaySnapshot, bool, float]:
        """Coalesced manual refresh gated by ``refresh_cooldown_seconds`` (default 3s).

        Returns ``(snapshot, refreshed, cooldown_remaining_seconds)``.
        """
        now_mono = self._monotonic()
        cooldown = self._settings.refresh_cooldown_seconds
        if self._last_manual_refresh_at is not None:
            elapsed = now_mono - self._last_manual_refresh_at
            if elapsed < cooldown:
                remaining = round(max(0.0, cooldown - elapsed), 2)
                snapshot = self.get_snapshot()
                if snapshot is None:
                    now_ict = to_ict(self._clock())
                    snapshot = IntradaySnapshot(
                        as_of=None,
                        session_phase=classify_session_phase(now_ict, self._holidays),
                    )
                return snapshot, False, remaining

        self._last_manual_refresh_at = now_mono
        snapshot = await self.refresh_once(force=True)
        return snapshot, True, 0.0

    def start(self) -> None:
        """Start the background polling loop (idempotent)."""
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="intraday-poller")

    async def stop(self) -> None:
        """Stop and await the background polling loop cleanly."""
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _sleep_or_stop(self, seconds: float) -> None:
        delay = max(0.05, min(seconds, _MAX_SLEEP_CHUNK_SECONDS))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop_event.wait(), timeout=delay)

    async def _run_loop(self) -> None:
        """Session-aware background loop."""
        while not self._stop_event.is_set():
            now_ict = to_ict(self._clock())
            phase = classify_session_phase(now_ict, self._holidays)
            current = self._store.get_snapshot(now_ict)

            if is_active_session(phase):
                await self.refresh_once(force=True)
                await self._sleep_or_stop(self._settings.poll_interval_seconds)
            else:
                # Perform 1 bootstrap fetch if snapshot is empty, then sleep until next open.
                if current is None or current.as_of is None:
                    await self.refresh_once(force=True)
                wait_seconds = seconds_until_next_session_open(self._clock(), self._holidays)
                await self._sleep_or_stop(max(1.0, wait_seconds))


__all__ = ["IntradayPoller"]
