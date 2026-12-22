"""Tests for POST /api/v1/v2/price-range."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import data as data_pkg
from app.main import create_app
from data.context import DataContext
from data.db.base import create_all, session_scope
from data.offline import StaticHttpClient
from data.settings import get_settings
from data.v2.precompute_schemas import TickerRecord
from data.v2.schemas import AdjustedOHLCV
from data.v2.store import V2Store

TODAY = date(2026, 12, 10)


def _weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    cursor = start
    while len(days) < count:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("VNOPT_DATABASE_URL", f"sqlite:///{tmp_path / 'pr.db'}")
    monkeypatch.setenv("VNOPT_PROVIDER_ORDER", "kbs")
    get_settings.cache_clear()
    context = DataContext(
        get_settings(), http=StaticHttpClient({}), today_provider=lambda: TODAY
    )
    assert context.engine is not None
    create_all(context.engine)
    data_pkg.set_context(context)

    days = _weekdays(date(2025, 11, 1), 260)
    last = days[-1]
    with session_scope(context.session_factory) as session:
        store = V2Store(session)
        store.upsert_ticker_master(
            [
                TickerRecord(ticker="FPT", exchange="HOSE", source="test", data_as_of=last),
                TickerRecord(ticker="PVS", exchange="HNX", source="test", data_as_of=last),
            ]
        )
        fpt_bars = [
            AdjustedOHLCV(
                date=day,
                open=100_000.0,
                high=102_000.0 if idx < len(days) - 1 else 107_000.0,
                low=98_000.0 if idx < len(days) - 1 else 100_000.0,
                close=100_000.0 if idx < len(days) - 1 else 107_000.0,
                close_raw=100_000.0 if idx < len(days) - 1 else 107_000.0,
                volume=500_000,
                source="test",
            )
            for idx, day in enumerate(days)
        ]
        # In-window pre-ex-date SSI bar: open/high/low/close are already adjusted,
        # while close_raw holds the unadjusted close (2x close_adj). high/low must
        # NOT be rescaled a second time by close_adj / close_raw.
        fpt_bars[-200] = AdjustedOHLCV(
            date=days[-200],
            open=90_000.0,
            high=115_000.0,
            low=85_000.0,
            close=92_000.0,
            close_raw=184_000.0,
            volume=500_000,
            source="ssi_statistics",
        )
        store.upsert_prices(
            "FPT", fpt_bars, price_adjustment_basis="ssi_adjusted", data_as_of=last
        )
        pvs_tail = days[-10:]
        pvs_bars = [
            AdjustedOHLCV(
                date=day,
                open=30_000.0,
                high=31_000.0,
                low=29_000.0,
                close=30_000.0 if idx < len(pvs_tail) - 1 else 27_000.0,
                close_raw=30_000.0 if idx < len(pvs_tail) - 1 else 27_000.0,
                volume=300_000,
                source="test",
            )
            for idx, day in enumerate(pvs_tail)
        ]
        store.upsert_prices(
            "PVS", pvs_bars, price_adjustment_basis="raw", data_as_of=last
        )

    with TestClient(create_app()) as test_client:
        yield test_client
    data_pkg.set_context(None)
    get_settings.cache_clear()


def test_post_price_range_returns_windows_and_missing(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/v2/price-range",
        json={"symbols": ["fpt", "PVS", "NOSUCH"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["missing"] == ["NOSUCH"]
    assert [item["symbol"] for item in body["items"]] == ["FPT", "PVS"]

    fpt = body["items"][0]
    assert fpt["exchange"] == "HOSE"
    assert fpt["price_status"] == "ceiling"
    assert fpt["change_1d_pct"] == pytest.approx(7.0)
    assert fpt["windows"]["1y"]["sessions_used"] == 252
    # Pre-ex-date SSI bar's high/low (115k/85k) are already adjusted and must not be
    # double-scaled by close_adj / close_raw (which would yield 42.5k low and 107k high).
    assert fpt["windows"]["1y"]["low"] == pytest.approx(85_000.0)
    assert fpt["windows"]["1y"]["high"] == pytest.approx(115_000.0)

    pvs = body["items"][1]
    assert pvs["exchange"] == "HNX"
    assert pvs["price_status"] == "floor"
    assert pvs["change_1d_pct"] == pytest.approx(-10.0)
    assert pvs["windows"]["1y"]["sessions_used"] == 10
    assert pvs["windows"]["1y"]["window_sessions"] == 252


def test_post_price_range_validates_payload(client: TestClient) -> None:
    empty_resp = client.post("/api/v1/v2/price-range", json={"symbols": []})
    assert empty_resp.status_code == 422

    too_many = client.post(
        "/api/v1/v2/price-range",
        json={"symbols": [f"T{i}" for i in range(51)]},
    )
    assert too_many.status_code == 422
