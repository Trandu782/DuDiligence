"""Price-gap adjustment heuristic: safeguards and back-adjustment."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from data.v2.adjustment import (
    HEURISTIC_LABEL,
    HNX_CUTOVER_LAST_SESSION,
    HOSE_CUTOVER_FIRST_SESSION,
    adjust_price_gaps,
    effective_exchange_on,
    exchange_daily_limit,
    exchange_daily_limit_for_date,
    load_hnx_migrated_tickers,
)
from data.v2.adjustment_quality import find_adjustment_anomalies
from data.v2.quality import SuspiciousReturnsCheck, V2QualityContext
from data.v2.schemas import AdjustedOHLCV


def _bar(day: date, close: float, *, volume: int = 1000) -> AdjustedOHLCV:
    """Build a daily bar with O=H=L=C for simple arithmetic."""
    return AdjustedOHLCV(
        date=day, open=close, high=close, low=close, close=close, volume=volume, source="kbs"
    )


def _weekdays(count: int, start: date = date(2024, 1, 2)) -> list[date]:
    """Return ``count`` consecutive weekday dates from ``start``."""
    days: list[date] = []
    cursor = start
    while len(days) < count:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def test_split_gap_back_adjusts_earlier_closes() -> None:
    days = _weekdays(4)
    bars = [_bar(days[0], 100), _bar(days[1], 100), _bar(days[2], 100), _bar(days[3], 50)]
    result = adjust_price_gaps(bars, exchange="HOSE")
    assert [bar.close for bar in result.bars] == [50.0, 50.0, 50.0, 50.0]
    assert len(result.events) == 1
    assert result.events[0].implied_factor == 0.5
    assert result.heuristic is True
    assert result.label == HEURISTIC_LABEL


def test_normal_move_is_not_adjusted() -> None:
    days = _weekdays(3)
    bars = [_bar(days[0], 100), _bar(days[1], 103), _bar(days[2], 106)]
    result = adjust_price_gaps(bars, exchange="HOSE")
    assert [bar.close for bar in result.bars] == [100.0, 103.0, 106.0]
    assert result.events == []


def test_ipo_first_day_is_skipped() -> None:
    days = _weekdays(3)
    bars = [_bar(days[0], 100), _bar(days[1], 200), _bar(days[2], 206)]
    result = adjust_price_gaps(bars, exchange="HOSE")
    # The 100 -> 200 pair starts at the first bar (IPO), so it is never a gap;
    # 200 -> 206 is an ordinary +3% move.
    assert result.events == []
    assert [bar.close for bar in result.bars] == [100.0, 200.0, 206.0]


def test_post_suspension_resumption_is_skipped() -> None:
    days = _weekdays(2)  # 2024-01-02, 2024-01-03
    resume = days[1] + timedelta(days=14)  # many missing trading days
    bars = [_bar(days[0], 100), _bar(days[1], 100), _bar(resume, 40)]
    result = adjust_price_gaps(bars, exchange="HOSE")
    assert result.events == []


def test_zero_volume_prior_bar_is_skipped() -> None:
    days = _weekdays(3)
    bars = [_bar(days[0], 100), _bar(days[1], 100, volume=0), _bar(days[2], 40)]
    result = adjust_price_gaps(bars, exchange="HOSE")
    assert result.events == []


def test_implausible_factor_is_skipped() -> None:
    days = _weekdays(3)
    bars = [_bar(days[0], 100), _bar(days[1], 100), _bar(days[2], 1)]
    result = adjust_price_gaps(bars, exchange="HOSE")
    assert result.events == []


def test_per_exchange_limit() -> None:
    days = _weekdays(3)
    bars = [_bar(days[0], 100), _bar(days[1], 100), _bar(days[2], 92)]  # -8%
    assert len(adjust_price_gaps(bars, exchange="HOSE").events) == 1
    assert adjust_price_gaps(bars, exchange="HNX").events == []
    assert adjust_price_gaps(bars, exchange="UPCoM").events == []


def test_multiple_events_are_cumulative() -> None:
    days = _weekdays(4)
    bars = [_bar(days[0], 100), _bar(days[1], 100), _bar(days[2], 50), _bar(days[3], 25)]
    result = adjust_price_gaps(bars, exchange="HOSE")
    assert len(result.events) == 2
    assert [round(bar.close, 6) for bar in result.bars] == [25.0, 25.0, 25.0, 25.0]


def test_volume_is_unchanged() -> None:
    days = _weekdays(4)
    bars = [_bar(days[0], 100, volume=11), _bar(days[1], 100, volume=12),
            _bar(days[2], 100, volume=13), _bar(days[3], 50, volume=14)]
    result = adjust_price_gaps(bars, exchange="HOSE")
    assert [bar.volume for bar in result.bars] == [11, 12, 13, 14]


def test_exchange_daily_limit_is_case_insensitive() -> None:
    assert exchange_daily_limit("hose") == 0.07
    assert exchange_daily_limit("HNX") == 0.10
    assert exchange_daily_limit("upcom") == 0.15
    assert exchange_daily_limit("unknown") == 0.07


def test_migrated_hnx_ticker_uses_date_aware_limits() -> None:
    """Migrated HNX -> HOSE stocks use ±10% through 2026-12-23 and ±7% from 2026-12-28."""
    archived = load_hnx_migrated_tickers()
    assert "PVS" in archived
    assert "VCB" not in archived

    assert effective_exchange_on(date(2026, 12, 22), "HOSE", ticker="PVS") == "HNX"
    assert effective_exchange_on(HNX_CUTOVER_LAST_SESSION, "HOSE", ticker="PVS") == "HNX"
    assert effective_exchange_on(HOSE_CUTOVER_FIRST_SESSION, "HOSE", ticker="PVS") == "HOSE"
    assert effective_exchange_on(date(2026, 12, 29), "HOSE", ticker="PVS") == "HOSE"
    assert exchange_daily_limit_for_date(date(2026, 12, 22), "HOSE", ticker="PVS") == 0.10
    assert exchange_daily_limit_for_date(date(2026, 12, 29), "HOSE", ticker="PVS") == 0.07

    # Series for a migrated HNX stock after ticker_master flips to HOSE:
    # - 2026-12-22: +9.5% move (legal on HNX ±10%, must NOT be adjusted)
    # - 2026-12-24..25: suspended (resumes 2026-12-28 on HOSE)
    # - 2026-12-29: -8.5% gap (exceeds HOSE ±7% + 0.5% buffer, MUST be caught)
    bars = [
        _bar(date(2026, 12, 18), 100.0),
        _bar(date(2026, 12, 21), 100.0),
        _bar(date(2026, 12, 22), 109.5),  # +9.5% on HNX
        _bar(date(2026, 12, 23), 109.5),
        _bar(date(2026, 12, 28), 109.5),
        _bar(date(2026, 12, 29), 100.1925),  # -8.5% on HOSE
    ]

    result = adjust_price_gaps(bars, exchange="HOSE", ticker="PVS")
    assert [event.date for event in result.events] == [date(2026, 12, 29)]
    # Relative move between 2026-12-21 and 2026-12-22 is preserved at +9.5%
    assert result.bars[2].close / result.bars[1].close - 1.0 == pytest.approx(0.095)

    # A native HOSE ticker with the identical 9.5% move on 2026-12-22 IS flagged as a gap.
    hose_result = adjust_price_gaps(bars, exchange="HOSE", ticker="VCB")
    assert [event.date for event in hose_result.events] == [
        date(2026, 12, 22),
        date(2026, 12, 29),
    ]


def test_prior_exchange_override_controls_date_aware_limit() -> None:
    bars = [
        _bar(date(2026, 12, 18), 100.0),
        _bar(date(2026, 12, 21), 100.0),
        _bar(date(2026, 12, 22), 109.5),
        _bar(date(2026, 12, 23), 109.5),
    ]
    result = adjust_price_gaps(
        bars,
        exchange="HOSE",
        prior_exchange=("HNX", date(2026, 12, 23)),
    )
    assert result.events == []


def test_quality_checks_use_widest_limit_for_historical_hnx_moves() -> None:
    """SuspiciousReturnsCheck and find_adjustment_anomalies keep widest 15% threshold."""
    bars = [
        _bar(date(2026, 12, 18), 100.0),
        _bar(date(2026, 12, 21), 100.0),
        _bar(date(2026, 12, 22), 109.5),  # +9.5% historical HNX move
        _bar(date(2026, 12, 23), 109.5),
    ]
    ctx = V2QualityContext(ticker="PVS", exchange="HOSE", bars=bars)
    assert SuspiciousReturnsCheck().run(ctx) == []
    assert find_adjustment_anomalies("PVS", bars) == []
