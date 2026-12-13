"""Unit tests for pure intraday stream transitions, analytics blocks, and session phases."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from data.calendar import VIETNAM_UTC_OFFSET
from data.v2.intraday.schemas import RawIntradayQuote
from data.v2.intraday.snapshot_store import IntradaySnapshotStore
from data.v2.intraday.stream_pure import (
    classify_session_phase,
    is_active_session,
    is_provisional_phase,
    record_poll_error,
    reduce_snapshot,
    seconds_until_next_session_open,
    update_minute_bars,
)
from data.v2.intraday.symbol_set import SymbolMeta, UniverseSymbolSet


def _ict(year: int, month: int, day: int, hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=VIETNAM_UTC_OFFSET)


def _sample_universe() -> UniverseSymbolSet:
    return UniverseSymbolSet.from_metas(
        [
            SymbolMeta(symbol="VCB", exchange="HOSE", sector="Banks"),
            SymbolMeta(symbol="FPT", exchange="HOSE", sector="Technology"),
            SymbolMeta(symbol="SHB", exchange="HOSE", sector="Banks"),
            SymbolMeta(symbol="PVS", exchange="HNX", sector="Oil & Gas"),
        ]
    )


def test_classify_session_phase_all_windows_and_holidays() -> None:
    # Wednesday 2026-11-25 is a confirmed trading day.
    assert classify_session_phase(_ict(2026, 11, 25, 8, 59)) == "PRE_OPEN"
    assert classify_session_phase(_ict(2026, 11, 25, 9, 0)) == "ATO"
    assert classify_session_phase(_ict(2026, 11, 25, 9, 14, 59)) == "ATO"
    assert classify_session_phase(_ict(2026, 11, 25, 9, 15)) == "CONTINUOUS_AM"
    assert classify_session_phase(_ict(2026, 11, 25, 11, 30)) == "LUNCH_BREAK"
    assert classify_session_phase(_ict(2026, 11, 25, 13, 0)) == "CONTINUOUS_PM"
    assert classify_session_phase(_ict(2026, 11, 25, 14, 30)) == "ATC"
    assert classify_session_phase(_ict(2026, 11, 25, 14, 45)) == "CLOSED"

    # Confirmed holiday (Tue 2026-11-24) and weekend (Sat 2026-11-28) -> CLOSED
    assert classify_session_phase(_ict(2026, 11, 24, 10, 0)) == "CLOSED"
    assert classify_session_phase(_ict(2026, 11, 28, 10, 0)) == "CLOSED"

    assert is_active_session("ATO") is True
    assert is_active_session("CONTINUOUS_AM") is True
    assert is_active_session("LUNCH_BREAK") is False
    assert is_active_session("CLOSED") is False

    assert is_provisional_phase("CONTINUOUS_AM") is True
    assert is_provisional_phase("LUNCH_BREAK") is True
    assert is_provisional_phase("CLOSED") is False
    assert is_provisional_phase("PRE_OPEN") is False


def test_seconds_until_next_session_open() -> None:
    holidays = frozenset({date(2026, 11, 24)})
    # Pre-open at 08:30 -> 30 minutes = 1800s
    assert seconds_until_next_session_open(_ict(2026, 11, 25, 8, 30), holidays) == 1800.0
    # Active session -> 0s
    assert seconds_until_next_session_open(_ict(2026, 11, 25, 10, 0), holidays) == 0.0
    # Lunch break at 12:00 -> 13:00 = 3600s
    assert seconds_until_next_session_open(_ict(2026, 11, 25, 12, 0), holidays) == 3600.0
    # Monday after close (2026-11-23 15:00) skips Tuesday holiday (2026-11-24) to Wed 09:00
    assert seconds_until_next_session_open(_ict(2026, 11, 23, 15, 0), holidays) == 42 * 3600.0


def test_reduce_snapshot_immutability_blocks_and_settlement() -> None:
    universe = _sample_universe()
    raw_batch = [
        # Advancer hitting ceiling
        RawIntradayQuote(
            symbol="VCB",
            ref_price=50000,
            ceiling_price=53500,
            floor_price=46500,
            last_price=53500,
            matched_volume=500,
            total_volume=100_000,
            total_value=5_300_000_000,
            avg_price=53000,
            foreign_buy_vol=20_000,
            foreign_sell_vol=5_000,
        ),
        # Decliner hitting floor
        RawIntradayQuote(
            symbol="FPT",
            ref_price=100000,
            ceiling_price=107000,
            floor_price=93000,
            last_price=93000,
            matched_volume=300,
            total_volume=50_000,
            total_value=4_700_000_000,
            avg_price=94000,
            foreign_buy_vol=1_000,
            foreign_sell_vol=6_000,
        ),
        # ATO illiquid ticker: last_price=0, expected_price=0 -> falls back to ref_price (unchanged)
        RawIntradayQuote(
            symbol="SHB",
            ref_price=12000,
            ceiling_price=12800,
            floor_price=11200,
            last_price=0,
            expected_price=0,
            matched_volume=0,
            total_volume=0,
            total_value=0,
        ),
        # Out-of-universe ticker should be ignored
        RawIntradayQuote(symbol="IGNORED", ref_price=10000, last_price=10500),
    ]

    t1 = _ict(2026, 11, 25, 9, 5)
    snap1 = reduce_snapshot(None, raw_batch, universe, t1, "ATO", provider_used="vps")

    assert snap1.is_provisional is True
    assert snap1.provider_used == "vps"
    assert set(snap1.quotes.keys()) == {"VCB", "FPT", "SHB"}

    # Verify SHB did NOT drop to -100%
    assert snap1.quotes["SHB"].effective_price == 12000.0
    assert snap1.quotes["SHB"].change == 0.0
    assert snap1.quotes["SHB"].change_pct == 0.0

    # Verify analytics blocks
    assert snap1.blocks.breadth.advancers == 1
    assert snap1.blocks.breadth.decliners == 1
    assert snap1.blocks.breadth.unchanged == 1
    assert snap1.blocks.breadth.ceiling_hits == 1
    assert snap1.blocks.breadth.floor_hits == 1
    assert snap1.blocks.breadth.total_tickers == 3
    assert snap1.blocks.liquidity.total_volume == 150_000
    assert snap1.blocks.liquidity.total_value == 10_000_000_000.0
    assert snap1.blocks.foreign_flow.buy_volume == 21_000
    assert snap1.blocks.foreign_flow.sell_volume == 11_000
    assert snap1.blocks.foreign_flow.net_volume == 10_000
    # Estimated net value: VCB (+15000 * 53000) + FPT (-5000 * 94000) = 795M - 470M = 325M
    assert snap1.blocks.foreign_flow.estimated_net_value == pytest.approx(325_000_000.0)
    assert [s.sector for s in snap1.blocks.sector_summary] == ["Banks", "Technology"]
    assert snap1.blocks.sector_summary[0].ticker_count == 2
    assert snap1.blocks.sector_summary[0].avg_change_pct == pytest.approx(3.5)

    # Transition to CLOSED (14:46 ICT) with partial update: previous snapshot remains untouched.
    t2 = _ict(2026, 11, 25, 14, 46)
    snap2 = reduce_snapshot(snap1, [], universe, t2, "CLOSED", provider_used="vps")
    assert snap1.is_provisional is True
    assert snap1.quotes["VCB"].is_provisional is True
    assert snap2.is_provisional is False
    assert all(not q.is_provisional for q in snap2.quotes.values())


def test_record_poll_error_preserves_quotes() -> None:
    universe = _sample_universe()
    t1 = _ict(2026, 11, 25, 10, 0)
    snap1 = reduce_snapshot(
        None,
        [RawIntradayQuote(symbol="VCB", ref_price=50000, last_price=50500)],
        universe,
        t1,
        "CONTINUOUS_AM",
        provider_used="vps",
    )
    t2 = _ict(2026, 11, 25, 10, 0, 12)
    err_snap = record_poll_error(snap1, t2, "CONTINUOUS_AM")
    assert err_snap.error_count == 1
    assert err_snap.stale_seconds == 12.0
    assert "VCB" in err_snap.quotes
    assert snap1.error_count == 0


def test_minute_bars_provisional_to_settled_and_store_rollover() -> None:
    universe = _sample_universe()
    store = IntradaySnapshotStore(max_bars_per_symbol=5)

    # Tick 1 at 09:15:10
    s1 = reduce_snapshot(
        None,
        [
            RawIntradayQuote(
                symbol="VCB",
                ref_price=50000,
                last_price=50100,
                matched_volume=100,
                total_volume=1000,
            )
        ],
        universe,
        _ict(2026, 11, 25, 9, 15, 10),
        "CONTINUOUS_AM",
        provider_used="vps",
    )
    store.swap_snapshot(s1)

    # Tick 2 in same minute 09:15:40 (price higher, +500 total_volume)
    s2 = reduce_snapshot(
        s1,
        [
            RawIntradayQuote(
                symbol="VCB",
                ref_price=50000,
                last_price=50300,
                matched_volume=500,
                total_volume=1500,
            )
        ],
        universe,
        _ict(2026, 11, 25, 9, 15, 40),
        "CONTINUOUS_AM",
        provider_used="vps",
    )
    store.swap_snapshot(s2)

    bars = store.get_bars("VCB")
    assert len(bars) == 1
    assert bars[0].open == 50100.0
    assert bars[0].high == 50300.0
    assert bars[0].close == 50300.0
    assert bars[0].volume == 600  # 100 initial + 500 delta
    assert bars[0].is_provisional is True

    # Tick 3 at next minute 09:16:05 -> 09:15 settles (False), 09:16 is provisional (True)
    s3 = reduce_snapshot(
        s2,
        [
            RawIntradayQuote(
                symbol="VCB",
                ref_price=50000,
                last_price=50200,
                matched_volume=200,
                total_volume=1700,
            )
        ],
        universe,
        _ict(2026, 11, 25, 9, 16, 5),
        "CONTINUOUS_AM",
        provider_used="vps",
    )
    store.swap_snapshot(s3)
    bars = store.get_bars("VCB")
    assert len(bars) == 2
    assert bars[0].is_provisional is False
    assert bars[1].is_provisional is True

    # Tick 4 post-14:45 CLOSED -> all bars settled
    s4 = reduce_snapshot(
        s3,
        [
            RawIntradayQuote(
                symbol="VCB",
                ref_price=50000,
                last_price=50200,
                matched_volume=0,
                total_volume=1700,
            )
        ],
        universe,
        _ict(2026, 11, 25, 14, 46, 0),
        "CLOSED",
        provider_used="vps",
    )
    store.swap_snapshot(s4)
    bars = store.get_bars("VCB")
    assert all(not b.is_provisional for b in bars)

    # Next trading day clears previous session ring buffer
    s5 = reduce_snapshot(
        None,
        [
            RawIntradayQuote(
                symbol="VCB",
                ref_price=50200,
                last_price=50400,
                matched_volume=100,
                total_volume=100,
            )
        ],
        universe,
        _ict(2026, 11, 26, 9, 15, 0),
        "CONTINUOUS_AM",
        provider_used="vps",
    )
    store.swap_snapshot(s5)
    next_day_bars = store.get_bars("VCB")
    assert len(next_day_bars) == 1
    assert next_day_bars[0].minute_ts == _ict(2026, 11, 26, 9, 15, 0)

    # Pure update_minute_bars respects max_bars cap
    capped = update_minute_bars(
        tuple(next_day_bars),
        100,
        s5.quotes["VCB"],
        _ict(2026, 11, 26, 9, 16, 0),
        "CONTINUOUS_AM",
        max_bars=1,
    )
    assert len(capped) == 1
    assert capped[0].minute_ts == _ict(2026, 11, 26, 9, 16, 0)
