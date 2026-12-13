"""Atomic in-memory snapshot holder and current-session 1-minute bar ring buffer.

Zero database writes: holds only the latest immutable :class:`IntradaySnapshot`
reference plus a bounded per-ticker 1-minute bar ring buffer for the current ICT
trading date (RAM < 50 MB across 499 tickers).
"""

from __future__ import annotations

import threading
from datetime import date, datetime

from data.v2.intraday.schemas import IntradaySnapshot, MinuteBar
from data.v2.intraday.stream_pure import to_ict, update_minute_bars


class IntradaySnapshotStore:
    """Thread-safe atomic reference store for intraday quotes and 1-minute bars."""

    def __init__(self, *, max_bars_per_symbol: int = 300) -> None:
        self._max_bars_per_symbol = max_bars_per_symbol
        self._lock = threading.RLock()
        self._snapshot: IntradaySnapshot | None = None
        self._session_date: date | None = None
        self._bars: dict[str, tuple[MinuteBar, ...]] = {}
        self._last_total_volumes: dict[str, int] = {}

    def get_snapshot(self, now_ict: datetime | None = None) -> IntradaySnapshot | None:
        """Return the latest immutable snapshot, optionally refreshing ``stale_seconds``."""
        snapshot = self._snapshot
        if snapshot is None or now_ict is None or snapshot.as_of is None:
            return snapshot
        stale = max(0.0, (to_ict(now_ict) - to_ict(snapshot.as_of)).total_seconds())
        return snapshot.model_copy(update={"stale_seconds": round(stale, 2)})

    def swap_snapshot(
        self,
        new_snapshot: IntradaySnapshot,
        *,
        update_bars: bool = True,
    ) -> None:
        """Atomically publish ``new_snapshot`` and advance the current-session bar buffer."""
        with self._lock:
            self._snapshot = new_snapshot
            if not update_bars or new_snapshot.as_of is None or not new_snapshot.quotes:
                return

            moment = to_ict(new_snapshot.as_of)
            current_date = moment.date()
            if self._session_date is not None and self._session_date != current_date:
                # Reset ring buffer at the start of a new ICT trading date.
                self._bars.clear()
                self._last_total_volumes.clear()
            self._session_date = current_date

            for sym, quote in new_snapshot.quotes.items():
                prev_bars = self._bars.get(sym, ())
                prev_vol = self._last_total_volumes.get(sym)
                self._bars[sym] = update_minute_bars(
                    prev_bars,
                    prev_vol,
                    quote,
                    moment,
                    new_snapshot.session_phase,
                    max_bars=self._max_bars_per_symbol,
                )
                self._last_total_volumes[sym] = quote.total_volume

    def get_bars(self, symbol: str) -> list[MinuteBar]:
        """Return the current-session 1-minute bars for ``symbol`` (ascending by time)."""
        key = symbol.strip().upper()
        with self._lock:
            return list(self._bars.get(key, ()))

    def clear(self) -> None:
        """Clear all in-memory snapshots and minute bars (used by tests)."""
        with self._lock:
            self._snapshot = None
            self._session_date = None
            self._bars.clear()
            self._last_total_volumes.clear()


__all__ = ["IntradaySnapshotStore"]
