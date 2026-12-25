"""Pure, side-effect-free state transitions for the real-time intraday engine.

All functions in this module are deterministic and operate only on immutable
inputs, returning brand-new immutable models. No I/O, locks, or global state.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, time, timedelta

from core.market_rules import DEFAULT_MARKET_RULES
from data.benchmarks import BENCHMARKS, Benchmark
from data.calendar import VIETNAM_UTC_OFFSET, is_trading_day
from data.v2.intraday.blocks import compute_analytics_blocks
from data.v2.intraday.schemas import (
    IntradayAnalyticsBlocks,
    IntradayIndexQuote,
    IntradayQuote,
    IntradaySnapshot,
    MinuteBar,
    RawIntradayIndexQuote,
    RawIntradayQuote,
    SessionPhase,
)
from data.v2.intraday.symbol_set import UniverseSymbolSet

ATO_START = time(9, 0)
CONTINUOUS_AM_START = time(9, 15)
LUNCH_START = time(11, 30)
CONTINUOUS_PM_START = time(13, 0)
ATC_START = time(14, 30)
SESSION_CLOSE = time(14, 45)

_ACTIVE_PHASES: frozenset[SessionPhase] = frozenset(
    {"ATO", "CONTINUOUS_AM", "CONTINUOUS_PM", "ATC"}
)
_PROVISIONAL_PHASES: frozenset[SessionPhase] = frozenset(
    {"ATO", "CONTINUOUS_AM", "LUNCH_BREAK", "CONTINUOUS_PM", "ATC"}
)

#: Active canonical benchmark indices included in live intraday streams
#: (excludes discontinued indices such as ``HNXINDEX``).
ACTIVE_INTRADAY_BENCHMARKS: tuple[Benchmark, ...] = tuple(
    b for b in BENCHMARKS if b.discontinued_after is None
)
ACTIVE_INTRADAY_BENCHMARK_BY_CODE: dict[str, Benchmark] = {
    b.code: b for b in ACTIVE_INTRADAY_BENCHMARKS
}
ACTIVE_INTRADAY_INDEX_CODES: tuple[str, ...] = tuple(
    b.code for b in ACTIVE_INTRADAY_BENCHMARKS
)


def to_ict(moment: datetime) -> datetime:
    """Normalize ``moment`` to Vietnam wall-clock time (UTC+7).

    A naive datetime is treated as UTC, matching :mod:`data.calendar`.
    """
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(VIETNAM_UTC_OFFSET)


def classify_session_phase(
    now_ict: datetime,
    holidays: Iterable[date] = DEFAULT_MARKET_RULES.trading_holidays,
) -> SessionPhase:
    """Classify a wall-clock instant into the Vietnam exchange session phase."""
    moment = to_ict(now_ict)
    holiday_set = frozenset(holidays)
    if not is_trading_day(moment.date(), holiday_set):
        return "CLOSED"

    t = moment.time()
    if t < ATO_START:
        return "PRE_OPEN"
    if t < CONTINUOUS_AM_START:
        return "ATO"
    if t < LUNCH_START:
        return "CONTINUOUS_AM"
    if t < CONTINUOUS_PM_START:
        return "LUNCH_BREAK"
    if t < ATC_START:
        return "CONTINUOUS_PM"
    if t < SESSION_CLOSE:
        return "ATC"
    return "CLOSED"


def is_active_session(phase: SessionPhase) -> bool:
    """Return ``True`` when the exchange is actively matching or auctioning orders."""
    return phase in _ACTIVE_PHASES


def is_provisional_phase(phase: SessionPhase) -> bool:
    """Return ``True`` when intraday marks have not yet settled for the session.

    Active sessions and the midday lunch break are provisional; post-14:45 ICT
    (``CLOSED``) and ``PRE_OPEN`` are settled (``False``).
    """
    return phase in _PROVISIONAL_PHASES


def seconds_until_next_session_open(
    now_ict: datetime,
    holidays: Iterable[date] = DEFAULT_MARKET_RULES.trading_holidays,
) -> float:
    """Return seconds until the next active session open (09:00 or 13:00 ICT).

    Returns ``0.0`` when already inside an active session.
    """
    moment = to_ict(now_ict)
    holiday_set = frozenset(holidays)
    phase = classify_session_phase(moment, holiday_set)
    if is_active_session(phase):
        return 0.0

    if phase == "PRE_OPEN":
        target = datetime.combine(moment.date(), ATO_START, tzinfo=VIETNAM_UTC_OFFSET)
        return max(0.0, (target - moment).total_seconds())

    if phase == "LUNCH_BREAK":
        target = datetime.combine(moment.date(), CONTINUOUS_PM_START, tzinfo=VIETNAM_UTC_OFFSET)
        return max(0.0, (target - moment).total_seconds())

    # CLOSED (after 14:45 on a trading day, or weekend/holiday): find next trading day 09:00.
    next_day = moment.date() + timedelta(days=1)
    while not is_trading_day(next_day, holiday_set):
        next_day += timedelta(days=1)
    target = datetime.combine(next_day, ATO_START, tzinfo=VIETNAM_UTC_OFFSET)
    return max(0.0, (target - moment).total_seconds())


def compute_effective_price(
    last_price: float,
    expected_price: float,
    ref_price: float,
) -> float:
    """Apply the ATO/ATC zero-price guardrail so % change never drops to -100%.

    During ``09:00-09:15`` and ``14:30-14:45`` ICT (or for illiquid tickers with
    zero matched trades), providers often emit ``last_price == 0``. Fall back to
    ``expected_price`` (if positive) and then ``ref_price``.
    """
    if last_price > 0:
        return last_price
    if expected_price > 0:
        return expected_price
    return ref_price if ref_price > 0 else 0.0


def build_intraday_quote(
    raw: RawIntradayQuote,
    *,
    exchange: str,
    sector: str | None,
    company_name: str | None = None,
    market_cap: float | None = None,
    is_vn30: bool = False,
    now_ict: datetime,
    is_provisional: bool,
) -> IntradayQuote:
    """Convert one normalized :class:`RawIntradayQuote` into an immutable :class:`IntradayQuote`."""
    effective_price = compute_effective_price(
        last_price=raw.last_price,
        expected_price=raw.expected_price,
        ref_price=raw.ref_price,
    )
    if raw.ref_price > 0 and effective_price > 0:
        change = round(effective_price - raw.ref_price, 2)
        change_pct = round((change / raw.ref_price) * 100.0, 2)
    else:
        change = 0.0
        change_pct = 0.0

    total_value = raw.total_value
    if total_value <= 0 and raw.total_volume > 0:
        unit_price = raw.avg_price if raw.avg_price > 0 else effective_price
        total_value = round(unit_price * raw.total_volume, 2)

    return IntradayQuote(
        symbol=raw.symbol.strip().upper(),
        exchange=exchange,
        sector=sector,
        company_name=company_name,
        market_cap=market_cap,
        is_vn30=is_vn30,
        ref_price=raw.ref_price,
        ceiling_price=raw.ceiling_price,
        floor_price=raw.floor_price,
        last_price=raw.last_price,
        effective_price=effective_price,
        change=change,
        change_pct=change_pct,
        matched_volume=max(0, raw.matched_volume),
        total_volume=max(0, raw.total_volume),
        total_value=max(0.0, round(total_value, 2)),
        high_price=raw.high_price,
        low_price=raw.low_price,
        avg_price=raw.avg_price,
        foreign_buy_vol=max(0, raw.foreign_buy_vol),
        foreign_sell_vol=max(0, raw.foreign_sell_vol),
        foreign_net_vol=max(0, raw.foreign_buy_vol) - max(0, raw.foreign_sell_vol),
        bid_levels=raw.bid_levels,
        ask_levels=raw.ask_levels,
        is_provisional=is_provisional,
        updated_at=to_ict(now_ict),
    )


def build_intraday_index_quote(
    raw: RawIntradayIndexQuote,
    *,
    now_ict: datetime,
    is_provisional: bool,
) -> IntradayIndexQuote | None:
    """Convert a :class:`RawIntradayIndexQuote` into an active canonical :class:`IntradayIndexQuote`."""
    code = raw.code.strip().upper()
    benchmark = ACTIVE_INTRADAY_BENCHMARK_BY_CODE.get(code)
    if benchmark is None:
        return None

    ref_value = max(0.0, round(raw.ref_value, 2))
    value = round(raw.value, 2) if raw.value > 0 else ref_value

    if ref_value > 0 and value > 0:
        if value == ref_value:
            change = 0.0
            change_pct = 0.0
        else:
            delta = round(value - ref_value, 2)
            raw_change = round(raw.change, 2) if raw.change != 0 else delta
            change = -abs(raw_change) if delta < 0 else abs(raw_change)
            raw_change_pct = (
                round(raw.change_pct, 2)
                if raw.change_pct != 0
                else round((change / ref_value) * 100.0, 2)
            )
            change_pct = -abs(raw_change_pct) if change < 0 else abs(raw_change_pct)
    else:
        change = 0.0
        change_pct = 0.0

    return IntradayIndexQuote(
        code=benchmark.code,
        name=benchmark.name,
        exchange=benchmark.exchange,
        value=value,
        ref_value=ref_value,
        change=change,
        change_pct=change_pct,
        high=max(0.0, round(raw.high, 2)),
        low=max(0.0, round(raw.low, 2)),
        total_volume=max(0, raw.total_volume),
        total_value=max(0.0, round(raw.total_value, 2)),
        advancers=max(0, raw.advancers),
        decliners=max(0, raw.decliners),
        unchanged=max(0, raw.unchanged),
        is_provisional=is_provisional,
        updated_at=to_ict(now_ict),
    )


def reduce_snapshot(
    prev_snapshot: IntradaySnapshot | None,
    raw_quotes: Sequence[RawIntradayQuote],
    symbol_set: UniverseSymbolSet,
    now_ict: datetime,
    session_phase: SessionPhase,
    provider_used: str | None = None,
    raw_indices: Sequence[RawIntradayIndexQuote] | None = None,
) -> IntradaySnapshot:
    """Pure state transition: merge a raw batch into a new immutable :class:`IntradaySnapshot`.

    - Retains previous quotes for universe tickers temporarily omitted by a partial
      upstream response, updating their ``is_provisional`` flag to match ``session_phase``.
    - Filters incoming rows to ``symbol_set`` when ``symbol_set`` is non-empty.
    - Merges live benchmark index quotes ordered canonically
      (``VNINDEX``, ``VN30``, ``UPCOMINDEX``; discontinued indices such as
      ``HNXINDEX`` are excluded), retaining last-known active indices when
      ``raw_indices`` is omitted or empty.
    - Recomputes pre-aggregated analytics blocks once inside the reducer.
    """
    moment = to_ict(now_ict)
    provisional = is_provisional_phase(session_phase)
    enforce_universe = len(symbol_set) > 0

    merged: dict[str, IntradayQuote] = {}
    if prev_snapshot is not None:
        for sym, prev_q in prev_snapshot.quotes.items():
            if enforce_universe and sym not in symbol_set.by_symbol:
                continue
            if prev_q.is_provisional != provisional:
                merged[sym] = prev_q.model_copy(update={"is_provisional": provisional})
            else:
                merged[sym] = prev_q

    for raw in raw_quotes:
        sym = raw.symbol.strip().upper()
        if not sym:
            continue
        meta = symbol_set.by_symbol.get(sym)
        if enforce_universe and meta is None:
            continue
        exchange = meta.exchange if meta is not None else "HOSE"
        sector = meta.sector if meta is not None else None
        company_name = meta.company_name if meta is not None else None
        market_cap = meta.market_cap if meta is not None else None
        is_vn30 = meta.is_vn30 if meta is not None else False
        merged[sym] = build_intraday_quote(
            raw,
            exchange=exchange,
            sector=sector,
            company_name=company_name,
            market_cap=market_cap,
            is_vn30=is_vn30,
            now_ict=moment,
            is_provisional=provisional,
        )

    merged_indices: dict[str, IntradayIndexQuote] = {}
    if prev_snapshot is not None:
        for prev_idx in prev_snapshot.indices:
            if prev_idx.code not in ACTIVE_INTRADAY_BENCHMARK_BY_CODE:
                continue
            if prev_idx.is_provisional != provisional:
                merged_indices[prev_idx.code] = prev_idx.model_copy(
                    update={"is_provisional": provisional}
                )
            else:
                merged_indices[prev_idx.code] = prev_idx

    if raw_indices:
        for raw_idx in raw_indices:
            built_idx = build_intraday_index_quote(
                raw_idx,
                now_ict=moment,
                is_provisional=provisional,
            )
            if built_idx is not None:
                merged_indices[built_idx.code] = built_idx

    ordered_indices = [
        merged_indices[b.code]
        for b in ACTIVE_INTRADAY_BENCHMARKS
        if b.code in merged_indices
    ]

    blocks = compute_analytics_blocks(merged)
    resolved_provider = (
        provider_used
        if provider_used is not None
        else (prev_snapshot.provider_used if prev_snapshot is not None else None)
    )
    return IntradaySnapshot(
        as_of=moment,
        session_phase=session_phase,
        provider_used=resolved_provider,
        is_provisional=provisional,
        quotes=merged,
        indices=ordered_indices,
        blocks=blocks,
        stale_seconds=0.0,
        error_count=0,
    )


def record_poll_error(
    prev_snapshot: IntradaySnapshot | None,
    now_ict: datetime,
    session_phase: SessionPhase,
) -> IntradaySnapshot:
    """Return a new snapshot preserving last-known quotes while incrementing ``error_count``."""
    moment = to_ict(now_ict)
    provisional = is_provisional_phase(session_phase)
    if prev_snapshot is None:
        return IntradaySnapshot(
            as_of=None,
            session_phase=session_phase,
            provider_used=None,
            is_provisional=provisional,
            quotes={},
            blocks=IntradayAnalyticsBlocks(),
            stale_seconds=0.0,
            error_count=1,
        )

    stale = (
        max(0.0, (moment - to_ict(prev_snapshot.as_of)).total_seconds())
        if prev_snapshot.as_of is not None
        else 0.0
    )
    return prev_snapshot.model_copy(
        update={
            "session_phase": session_phase,
            "is_provisional": provisional,
            "stale_seconds": round(stale, 2),
            "error_count": prev_snapshot.error_count + 1,
        }
    )


def update_minute_bars(
    prev_bars: tuple[MinuteBar, ...],
    prev_total_volume: int | None,
    quote: IntradayQuote,
    now_ict: datetime,
    session_phase: SessionPhase,
    *,
    max_bars: int = 300,
) -> tuple[MinuteBar, ...]:
    """Pure 1-minute bar transition for a single ticker.

    - Completed earlier minutes are marked ``is_provisional=False`` (settled).
    - The in-flight current minute is ``is_provisional=True`` during active/lunch
      phases and ``is_provisional=False`` once ``session_phase == "CLOSED"`` (post-14:45 ICT).
    - Keeps at most ``max_bars`` bars in memory.
    """
    moment = to_ict(now_ict)
    minute_ts = moment.replace(second=0, microsecond=0)
    bar_provisional = is_provisional_phase(session_phase)

    # Settle any previously completed bars (or all bars if session is CLOSED).
    settled_bars: list[MinuteBar] = []
    for bar in prev_bars:
        if bar.minute_ts < minute_ts or not bar_provisional:
            if bar.is_provisional:
                settled_bars.append(bar.model_copy(update={"is_provisional": False}))
            else:
                settled_bars.append(bar)
        else:
            settled_bars.append(bar)

    price = quote.effective_price
    if price <= 0:
        return tuple(settled_bars[-max_bars:])

    if prev_total_volume is not None:
        vol_delta = max(0, quote.total_volume - prev_total_volume)
    else:
        vol_delta = max(0, quote.matched_volume)

    if settled_bars and settled_bars[-1].minute_ts == minute_ts:
        last = settled_bars[-1]
        settled_bars[-1] = MinuteBar(
            symbol=quote.symbol,
            minute_ts=minute_ts,
            open=last.open,
            high=max(last.high, price),
            low=min(last.low, price),
            close=price,
            volume=last.volume + vol_delta,
            is_provisional=bar_provisional,
        )
    else:
        settled_bars.append(
            MinuteBar(
                symbol=quote.symbol,
                minute_ts=minute_ts,
                open=price,
                high=price,
                low=price,
                close=price,
                volume=vol_delta,
                is_provisional=bar_provisional,
            )
        )

    if len(settled_bars) > max_bars:
        settled_bars = settled_bars[-max_bars:]
    return tuple(settled_bars)


__all__ = [
    "ACTIVE_INTRADAY_BENCHMARKS",
    "ACTIVE_INTRADAY_BENCHMARK_BY_CODE",
    "ACTIVE_INTRADAY_INDEX_CODES",
    "ATC_START",
    "ATO_START",
    "CONTINUOUS_AM_START",
    "CONTINUOUS_PM_START",
    "LUNCH_START",
    "SESSION_CLOSE",
    "build_intraday_index_quote",
    "build_intraday_quote",
    "classify_session_phase",
    "compute_effective_price",
    "is_active_session",
    "is_provisional_phase",
    "record_poll_error",
    "reduce_snapshot",
    "seconds_until_next_session_open",
    "to_ict",
    "update_minute_bars",
]
