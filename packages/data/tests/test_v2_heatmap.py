"""Tests for MarketHeatmapService: universe selection, timeframes, splits, empty DB."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from data.db.base import create_all, session_scope
from data.v2.analytics.heatmap import MarketHeatmapService, clear_heatmap_cache
from data.v2.analytics.universe_reader import clear_universe_cache
from data.v2.precompute_schemas import MarketCapRecord, TickerRecord
from data.v2.schemas import AdjustedOHLCV, SectorMap
from data.v2.store import V2Store


def _make_session_factory(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'heatmap.db'}", future=True)
    create_all(engine)
    return sessionmaker(bind=engine, future=True)


def _trading_days(start: date, count: int) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def test_heatmap_empty_db_raises_value_error(tmp_path) -> None:
    clear_heatmap_cache()
    clear_universe_cache()
    sf = _make_session_factory(tmp_path)
    with pytest.raises(ValueError, match="no stored price data"):
        MarketHeatmapService(sf).build("top100", "1D")


def test_heatmap_top100_vs_vn30_and_timeframes_and_adjusted_returns(tmp_path) -> None:
    clear_heatmap_cache()
    clear_universe_cache()
    sf = _make_session_factory(tmp_path)

    # Span late 2024 into early Feb 2025 so YTD, 1M, 1W, 1D, and CUSTOM all have distinct bars.
    days = _trading_days(date(2024, 12, 20), 35)
    latest = days[-1]

    with session_scope(sf) as session:
        store = V2Store(session)
        # Seed 105 stocks with positive market cap; first 5 are VN30, plus 1 VN30 without cap.
        tickers = [f"T{i:03d}" for i in range(105)]
        tickers.append("VNCAP0")

        store.upsert_ticker_master(
            [
                TickerRecord(
                    ticker=t,
                    exchange="HOSE" if idx % 2 == 0 else "HNX",
                    name="Vietnam Tech Corp" if t == "T000" else ("   " if t == "T001" else None),
                    source="test",
                    data_as_of=latest,
                )
                for idx, t in enumerate(tickers)
            ]
        )
        store.upsert_sectors(
            [
                SectorMap(
                    ticker=t,
                    exchange="HOSE",
                    icb_level2_name="Banks" if idx % 3 == 0 else "Technology",
                    source="test",
                    as_of=latest,
                )
                for idx, t in enumerate(tickers[:-1])
            ]
        )
        vn30_members = [*tickers[:5], "VNCAP0"]
        store.replace_membership("VN30", vn30_members, as_of=latest, source="test")

        for idx, t in enumerate(tickers):
            if t != "VNCAP0":
                store.upsert_market_cap(
                    MarketCapRecord(
                        symbol=t,
                        as_of=latest,
                        shares_outstanding=1_000_000,
                        market_cap=float((200 - idx) * 1_000_000_000),
                        basis="full",
                        source="test",
                        data_as_of=latest,
                    )
                )

        # Give T000 a corporate action split in close_raw while close_adj rises +10%.
        t0_bars: list[AdjustedOHLCV] = []
        for idx, day in enumerate(days):
            adj = 100.0 if idx < len(days) - 1 else 110.0
            # Pretend a 2-for-1 split happened on the final day in close_raw (55 raw vs 100 raw).
            raw = 100.0 if idx < len(days) - 1 else 55.0
            t0_bars.append(
                AdjustedOHLCV(
                    date=day,
                    open=raw,
                    high=raw,
                    low=raw,
                    close=adj,
                    close_raw=raw,
                    volume=500_000,
                    value=500_000 * raw,
                    source="test",
                )
            )
        store.upsert_prices(
            "T000", t0_bars, price_adjustment_basis="ssi_adjusted", data_as_of=latest
        )

        # Give T001 a steady +1% per session so 1D, 1W, 1M, YTD differ cleanly.
        t1_bars: list[AdjustedOHLCV] = []
        price = 50.0
        for day in days:
            t1_bars.append(
                AdjustedOHLCV(
                    date=day,
                    open=price,
                    high=price,
                    low=price,
                    close=price,
                    close_raw=price,
                    volume=100_000,
                    value=100_000 * price,
                    source="test",
                )
            )
            price *= 1.01
        store.upsert_prices(
            "T001", t1_bars, price_adjustment_basis="ssi_adjusted", data_as_of=latest
        )

    service = MarketHeatmapService(sf)

    # Top 100 cap slices to 100 items and excludes VNCAP0 (no market cap).
    top100 = service.build("top100", "1D")
    assert len(top100.items) == 100
    assert top100.items[0].ticker == "T000"
    assert top100.items[-1].ticker == "T099"
    assert all(item.ticker != "VNCAP0" for item in top100.items)

    # T000 uses adjusted close (+10.0%) for change_percent despite raw close halving (55.0).
    t0_item = top100.items[0]
    assert t0_item.company_name == "Vietnam Tech Corp"
    assert t0_item.close_price == pytest.approx(55.0)
    assert t0_item.change_percent == pytest.approx(10.0)
    assert t0_item.volume == 500_000
    assert t0_item.value == pytest.approx(500_000 * 55.0)
    t1_item = top100.items[1]
    assert t1_item.company_name is None

    # VN30 includes all 6 seeded VN30 members (including VNCAP0 with fallback cap 1.0).
    vn30 = service.build("vn30", "1D")
    assert len(vn30.items) == 6
    vncap0 = next(item for item in vn30.items if item.ticker == "VNCAP0")
    assert vncap0.market_cap == 1.0
    assert vncap0.sector == "Other"
    assert vncap0.change_percent is None

    # Multi-day windows on T001 show strictly increasing returns: 1D < 1W < 1M < YTD.
    p_1d = next(i for i in service.build("vn30", "1D").items if i.ticker == "T001").change_percent
    p_1w = next(i for i in service.build("vn30", "1W").items if i.ticker == "T001").change_percent
    p_1m = next(i for i in service.build("vn30", "1M").items if i.ticker == "T001").change_percent
    p_ytd = next(i for i in service.build("vn30", "YTD").items if i.ticker == "T001").change_percent
    assert p_1d is not None and p_1w is not None and p_1m is not None and p_ytd is not None
    assert p_1d < p_1w < p_1m < p_ytd

    # CUSTOM validation & calculation.
    with pytest.raises(ValueError, match="CUSTOM timeframe requires"):
        service.build("vn30", "CUSTOM")
    with pytest.raises(ValueError, match="custom_start must not be after"):
        service.build("vn30", "CUSTOM", custom_start=days[5], custom_end=days[1])

    custom = service.build("vn30", "CUSTOM", custom_start=days[2], custom_end=days[7])
    t1_custom = next(i for i in custom.items if i.ticker == "T001")
    assert t1_custom.change_percent == pytest.approx(((1.01**5) - 1.0) * 100.0)

    # Cache hit check.
    first = service.build_cached("vn30", "1D")
    second = service.build_cached("vn30", "1D")
    assert first.served_from_cache is False
    assert second.served_from_cache is True
