"""Unit tests for pure intraday stream transitions, analytics blocks, and session phases."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from data.calendar import VIETNAM_UTC_OFFSET
from data.v2.intraday.blocks import compute_analytics_blocks
from data.v2.intraday.schemas import IntradayQuote, RawIntradayIndexQuote, RawIntradayQuote
from data.v2.intraday.snapshot_store import IntradaySnapshotStore
from data.v2.intraday.stream_pure import (
    build_intraday_index_quote,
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
            SymbolMeta(
                symbol="VCB",
                exchange="HOSE",
                sector="Banks",
                market_cap=500_000_000_000_000.0,
                is_vn30=True,
            ),
            SymbolMeta(
                symbol="FPT",
                exchange="HOSE",
                sector="Technology",
                market_cap=200_000_000_000_000.0,
                is_vn30=True,
            ),
            SymbolMeta(
                symbol="SHB",
                exchange="HOSE",
                sector="Banks",
                market_cap=0.0,
                is_vn30=False,
            ),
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

    # Verify market_cap and is_vn30 propagate from SymbolMeta onto IntradayQuote
    assert snap1.quotes["VCB"].market_cap == 500_000_000_000_000.0
    assert snap1.quotes["VCB"].is_vn30 is True
    assert snap1.quotes["FPT"].market_cap == 200_000_000_000_000.0
    assert snap1.quotes["FPT"].is_vn30 is True
    assert snap1.quotes["SHB"].market_cap is None
    assert snap1.quotes["SHB"].is_vn30 is False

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

    # Verify per-exchange rollups always include canonical keys (HOSE and UPCOM only)
    assert set(snap1.blocks.by_exchange.keys()) == {"HOSE", "UPCOM"}
    assert snap1.blocks.by_exchange["HOSE"].breadth.total_tickers == 3
    assert snap1.blocks.by_exchange["HOSE"].liquidity.total_volume == 150_000
    assert snap1.blocks.by_exchange["HOSE"].foreign_flow.net_volume == 10_000
    assert snap1.blocks.by_exchange["UPCOM"].breadth.total_tickers == 0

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


def test_by_exchange_normalizes_hsx_and_upcom_aliases() -> None:
    universe = UniverseSymbolSet.from_metas(
        [
            SymbolMeta(symbol="AAA", exchange="HSX", sector="Materials"),
            SymbolMeta(symbol="BBB", exchange="HOSE", sector="Banks"),
            SymbolMeta(symbol="CCC", exchange="hnx", sector="Oil & Gas"),
            SymbolMeta(symbol="DDD", exchange="UPCoM", sector="Consumer"),
            SymbolMeta(symbol="EEE", exchange="upcom", sector="Consumer"),
        ]
    )
    raw_batch = [
        RawIntradayQuote(
            symbol="AAA",
            ref_price=10_000,
            last_price=10_500,
            total_volume=1_000,
            total_value=10_500_000,
            avg_price=10_500,
            foreign_buy_vol=200,
            foreign_sell_vol=50,
        ),
        RawIntradayQuote(
            symbol="BBB",
            ref_price=20_000,
            last_price=19_000,
            total_volume=2_000,
            total_value=38_000_000,
            avg_price=19_000,
            foreign_buy_vol=0,
            foreign_sell_vol=100,
        ),
        RawIntradayQuote(
            symbol="CCC",
            ref_price=30_000,
            last_price=30_000,
            total_volume=500,
            total_value=15_000_000,
            avg_price=30_000,
        ),
        RawIntradayQuote(
            symbol="DDD",
            ref_price=5_000,
            last_price=5_500,
            total_volume=400,
            total_value=2_200_000,
            avg_price=5_500,
            foreign_buy_vol=40,
            foreign_sell_vol=10,
        ),
        RawIntradayQuote(
            symbol="EEE",
            ref_price=8_000,
            last_price=7_500,
            total_volume=600,
            total_value=4_500_000,
            avg_price=7_500,
            foreign_buy_vol=10,
            foreign_sell_vol=60,
        ),
    ]
    snap = reduce_snapshot(
        None, raw_batch, universe, _ict(2026, 11, 25, 10, 0), "CONTINUOUS_AM", provider_used="vps"
    )
    by_ex = snap.blocks.by_exchange
    assert set(by_ex.keys()) == {"HOSE", "UPCOM"}

    # HSX and legacy HNX quotes both roll into HOSE
    hose = by_ex["HOSE"]
    assert hose.breadth.total_tickers == 3
    assert hose.breadth.advancers == 1
    assert hose.breadth.decliners == 1
    assert hose.breadth.unchanged == 1
    assert hose.liquidity.total_volume == 3_500
    assert hose.liquidity.total_value == 63_500_000.0
    assert hose.foreign_flow.buy_volume == 200
    assert hose.foreign_flow.sell_volume == 150
    assert hose.foreign_flow.net_volume == 50

    upcom = by_ex["UPCOM"]
    assert upcom.breadth.total_tickers == 2
    assert upcom.breadth.advancers == 1
    assert upcom.breadth.decliners == 1
    assert upcom.liquidity.total_volume == 1_000
    assert upcom.liquidity.total_value == 6_700_000.0
    assert upcom.foreign_flow.buy_volume == 50
    assert upcom.foreign_flow.sell_volume == 70
    assert upcom.foreign_flow.net_volume == -20

    # Per-exchange rollups sum to the top-level totals
    assert sum(b.breadth.total_tickers for b in by_ex.values()) == snap.blocks.breadth.total_tickers
    assert sum(b.liquidity.total_volume for b in by_ex.values()) == (
        snap.blocks.liquidity.total_volume
    )
    assert sum(b.liquidity.total_value for b in by_ex.values()) == pytest.approx(
        snap.blocks.liquidity.total_value
    )
    assert sum(b.foreign_flow.net_volume for b in by_ex.values()) == (
        snap.blocks.foreign_flow.net_volume
    )


def test_compute_analytics_blocks_rolls_stray_hnx_quote_into_hose() -> None:
    """Direct compute_analytics_blocks emits only HOSE/UPCOM and rolls stray HNX into HOSE."""
    now = _ict(2026, 12, 28, 10, 0)
    quotes = {
        "VCB": IntradayQuote(
            symbol="VCB",
            exchange="HOSE",
            sector="Banks",
            ref_price=50_000,
            ceiling_price=53_500,
            floor_price=46_500,
            last_price=51_000,
            effective_price=51_000,
            change=1_000,
            change_pct=2.0,
            matched_volume=100,
            total_volume=1_000,
            total_value=51_000_000.0,
            high_price=51_500,
            low_price=50_000,
            avg_price=51_000,
            foreign_buy_vol=200,
            foreign_sell_vol=50,
            foreign_net_vol=150,
            is_provisional=True,
            updated_at=now,
        ),
        "PVS": IntradayQuote(
            symbol="PVS",
            exchange="HNX",
            sector="Oil & Gas",
            ref_price=40_000,
            ceiling_price=42_800,
            floor_price=37_200,
            last_price=41_000,
            effective_price=41_000,
            change=1_000,
            change_pct=2.5,
            matched_volume=50,
            total_volume=500,
            total_value=20_500_000.0,
            high_price=41_200,
            low_price=40_000,
            avg_price=41_000,
            foreign_buy_vol=100,
            foreign_sell_vol=50,
            foreign_net_vol=50,
            is_provisional=True,
            updated_at=now,
        ),
    }
    blocks = compute_analytics_blocks(quotes)
    assert set(blocks.by_exchange.keys()) == {"HOSE", "UPCOM"}
    assert blocks.by_exchange["HOSE"].breadth.total_tickers == 2
    assert blocks.by_exchange["HOSE"].breadth.advancers == 2
    assert blocks.by_exchange["HOSE"].liquidity.total_volume == 1_500
    assert blocks.by_exchange["HOSE"].liquidity.total_value == 71_500_000.0
    assert blocks.by_exchange["HOSE"].foreign_flow.net_volume == 200
    assert blocks.by_exchange["UPCOM"].breadth.total_tickers == 0


def test_reduce_snapshot_orders_indices_and_retains_on_failure() -> None:
    universe = _sample_universe()
    raw_quotes = [RawIntradayQuote(symbol="VCB", ref_price=50_000, last_price=51_000)]
    # Provide indices out of canonical order + one unknown code
    raw_indices = [
        RawIntradayIndexQuote(
            code="UPCOMINDEX", value=119.48, ref_value=119.24, change=0.24, change_pct=0.2
        ),
        RawIntradayIndexQuote(
            code="HNXINDEX", value=228.32, ref_value=226.83, change=1.49, change_pct=0.66
        ),
        RawIntradayIndexQuote(
            code="VN30", value=1765.40, ref_value=1755.96, change=9.44, change_pct=0.54
        ),
        RawIntradayIndexQuote(
            code="VNINDEX", value=1662.02, ref_value=1660.10, change=1.92, change_pct=0.12
        ),
        RawIntradayIndexQuote(code="UNKNOWN", value=10.0, ref_value=10.0),
    ]

    snap1 = reduce_snapshot(
        None,
        raw_quotes,
        universe,
        _ict(2026, 11, 25, 10, 0),
        "CONTINUOUS_AM",
        provider_used="vps",
        raw_indices=raw_indices,
    )
    assert [idx.code for idx in snap1.indices] == ["VNINDEX", "VN30", "UPCOMINDEX"]
    assert [idx.name for idx in snap1.indices] == ["VN-Index", "VN30", "UPCoM-Index"]
    assert [idx.exchange for idx in snap1.indices] == ["HOSE", "HOSE", "UPCoM"]
    assert all(idx.is_provisional is True for idx in snap1.indices)

    # Next poll where index provider fails (raw_indices=None) during CLOSED phase:
    # last-known active indices are retained and transitioned to settled (is_provisional=False).
    snap2 = reduce_snapshot(
        snap1,
        raw_quotes,
        universe,
        _ict(2026, 11, 25, 14, 50),
        "CLOSED",
        provider_used="vps",
        raw_indices=None,
    )
    assert [idx.code for idx in snap2.indices] == ["VNINDEX", "VN30", "UPCOMINDEX"]
    assert all(idx.is_provisional is False for idx in snap2.indices)
    assert snap2.indices[0].value == 1662.02


def test_reduce_snapshot_preserves_bid_and_ask_order_book_levels() -> None:
    universe = _sample_universe()
    bids = ((49950.0, 12000), (49900.0, 25000), (49850.0, 8000))
    asks = ((50000.0, 15000), (50050.0, 9000), (50100.0, 30000))
    raw_quotes = [
        RawIntradayQuote(
            symbol="VCB",
            ref_price=50000,
            last_price=50000,
            bid_levels=bids,
            ask_levels=asks,
        ),
        RawIntradayQuote(symbol="FPT", ref_price=100000, last_price=100500),
    ]

    snap = reduce_snapshot(
        None,
        raw_quotes,
        universe,
        _ict(2026, 11, 25, 10, 0),
        "CONTINUOUS_AM",
        provider_used="vps",
    )

    assert snap.quotes["VCB"].bid_levels == bids
    assert snap.quotes["VCB"].ask_levels == asks
    assert snap.quotes["FPT"].bid_levels == ()
    assert snap.quotes["FPT"].ask_levels == ()


def test_build_intraday_index_quote_enforces_sign() -> None:
    now = _ict(2026, 11, 25, 10, 0)

    # Down day with unsigned/mismatched change and change_pct
    down = build_intraday_index_quote(
        RawIntradayIndexQuote(
            code="VNINDEX",
            value=1605.59,
            ref_value=1619.59,
            change=14.0,
            change_pct=0.86,
        ),
        now_ict=now,
        is_provisional=True,
    )
    assert down is not None
    assert down.change == -14.0
    assert down.change_pct == -0.86

    # Up day with mismatched negative change is corrected to positive
    up = build_intraday_index_quote(
        RawIntradayIndexQuote(
            code="VN30",
            value=1765.40,
            ref_value=1755.96,
            change=-9.44,
            change_pct=-0.54,
        ),
        now_ict=now,
        is_provisional=True,
    )
    assert up is not None
    assert up.change == 9.44
    assert up.change_pct == 0.54

    # Flat day zeroes out stale non-zero change/change_pct
    flat = build_intraday_index_quote(
        RawIntradayIndexQuote(
            code="UPCOMINDEX",
            value=119.24,
            ref_value=119.24,
            change=0.24,
            change_pct=0.20,
        ),
        now_ict=now,
        is_provisional=True,
    )
    assert flat is not None
    assert flat.change == 0.0
    assert flat.change_pct == 0.0

    # Discontinued HNXINDEX is excluded from live intraday quotes
    discontinued = build_intraday_index_quote(
        RawIntradayIndexQuote(
            code="HNXINDEX",
            value=228.32,
            ref_value=226.83,
            change=1.49,
            change_pct=0.66,
        ),
        now_ict=now,
        is_provisional=True,
    )
    assert discontinued is None

    # Zero ref_value stays at 0.0 / 0.0
    no_ref = build_intraday_index_quote(
        RawIntradayIndexQuote(
            code="UPCOMINDEX",
            value=119.48,
            ref_value=0.0,
            change=0.24,
            change_pct=0.20,
        ),
        now_ict=now,
        is_provisional=True,
    )
    assert no_ref is not None
    assert no_ref.change == 0.0
    assert no_ref.change_pct == 0.0
