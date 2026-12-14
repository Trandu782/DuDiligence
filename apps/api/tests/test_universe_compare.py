"""Tests for POST /api/v1/universe/compare."""

from __future__ import annotations

import math
from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import data as data_pkg
from app.main import create_app
from data.context import DataContext
from data.db.base import create_all, session_scope
from data.db.repositories import SqlIndexRepository
from data.models import PriceBar
from data.offline import StaticHttpClient
from data.settings import get_settings
from data.v2.precompute_schemas import TickerRecord
from data.v2.schemas import AdjustedOHLCV
from data.v2.store import V2Store

TODAY = date(2024, 1, 8)
START = date(2023, 1, 2)
END = START + timedelta(days=59)


def _index_series(start: date, count: int, *, base: float) -> list[PriceBar]:
    rows: list[PriceBar] = []
    for offset in range(count):
        close = base * (1.0 + 0.03 * math.sin(offset / 6.0) + 0.001 * offset)
        rows.append(
            PriceBar(
                date=start + timedelta(days=offset),
                open=close,
                high=close * 1.01,
                low=close * 0.99,
                close=close,
                adj_close=close,
                volume=100_000,
                value=2_000_000_000.0,
                source="test",
            )
        )
    return rows


def _v2_bars(start: date, count: int, *, base: float, phase: float) -> list[AdjustedOHLCV]:
    rows: list[AdjustedOHLCV] = []
    for offset in range(count):
        close = base * (1.0 + 0.05 * math.sin((offset + phase) / 5.0) + 0.002 * offset)
        rows.append(
            AdjustedOHLCV(
                date=start + timedelta(days=offset),
                open=close,
                high=close * 1.01,
                low=close * 0.99,
                close=close,
                close_raw=close,
                volume=100_000,
                value=2_000_000_000.0,
                source="test",
            )
        )
    return rows


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setenv("VNOPT_DATABASE_URL", f"sqlite:///{tmp_path / 'compare.db'}")
    monkeypatch.setenv("VNOPT_PROVIDER_ORDER", "kbs")
    get_settings.cache_clear()
    context = DataContext(
        get_settings(), http=StaticHttpClient({}), today_provider=lambda: TODAY
    )
    create_all(context.engine)
    data_pkg.set_context(context)
    with session_scope(context.session_factory) as session:
        store = V2Store(session)
        indices = SqlIndexRepository(session)
        seed = (("AAA", 50_000.0, 0.0), ("BBB", 30_000.0, 2.0))
        store.upsert_ticker_master(
            [
                TickerRecord(
                    ticker=code,
                    exchange="HOSE",
                    security_type="stock",
                    source="test",
                    data_as_of=TODAY,
                )
                for code, _, _ in seed
            ]
        )
        for code, base, phase in seed:
            store.upsert_prices(
                code,
                _v2_bars(START, 60, base=base, phase=phase),
                price_adjustment_basis="ssi_adjusted",
                data_as_of=TODAY,
            )
        indices.upsert_many("VNINDEX", _index_series(START, 60, base=1_200.0))
    with TestClient(create_app()) as test_client:
        yield test_client
    data_pkg.set_context(None)
    get_settings.cache_clear()


def test_compare_returns_benchmark_equal_weight_and_stocks(client: TestClient) -> None:
    response = client.post(
        "/api/v1/universe/compare",
        json={
            "symbols": ["aaa", "BBB", "AAA"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "benchmark": "VNINDEX",
        },
    )
    assert response.status_code == 200
    body = response.json()

    assert body["benchmark"]["code"] == "VNINDEX"
    assert len(body["benchmark"]["dates"]) == len(body["benchmark"]["growth"])
    assert len(body["benchmark"]["dates"]) > 0
    assert body["equal_weight"]["code"] == "EQUAL_WEIGHT"
    assert len(body["equal_weight"]["dates"]) == len(body["equal_weight"]["growth"])

    assert [item["symbol"] for item in body["stocks"]] == ["AAA", "BBB"]
    for item in body["stocks"]:
        assert len(item["dates"]) == len(item["growth"])
        assert item["excess_return"] == pytest.approx(
            item["total_return"] - body["benchmark"]["total_return"]
        )
    assert body["dropped"] == []


def test_compare_surfaces_dropped_symbol_in_dropped_and_warnings(client: TestClient) -> None:
    response = client.post(
        "/api/v1/universe/compare",
        json={
            "symbols": ["AAA", "MISSING"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "benchmark": "VNINDEX",
        },
    )
    assert response.status_code == 200
    body = response.json()

    assert [item["symbol"] for item in body["stocks"]] == ["AAA"]
    assert [item["code"] for item in body["dropped"]] == ["MISSING"]
    assert any("MISSING" in warning for warning in body["warnings"])


def test_compare_rejects_invalid_inputs_with_422(client: TestClient) -> None:
    bad_benchmark = client.post(
        "/api/v1/universe/compare",
        json={
            "symbols": ["AAA"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "benchmark": "NOPE",
        },
    )
    assert bad_benchmark.status_code == 422

    bad_dates = client.post(
        "/api/v1/universe/compare",
        json={
            "symbols": ["AAA"],
            "start": END.isoformat(),
            "end": START.isoformat(),
            "benchmark": "VNINDEX",
        },
    )
    assert bad_dates.status_code == 422

    empty_symbols = client.post(
        "/api/v1/universe/compare",
        json={
            "symbols": [],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "benchmark": "VNINDEX",
        },
    )
    assert empty_symbols.status_code == 422


def test_compare_returns_422_when_all_symbols_dropped(client: TestClient) -> None:
    response = client.post(
        "/api/v1/universe/compare",
        json={
            "symbols": ["NO_DATA_1", "NO_DATA_2"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "benchmark": "VNINDEX",
        },
    )
    assert response.status_code == 422
    assert "no price data" in response.json()["detail"].lower()
