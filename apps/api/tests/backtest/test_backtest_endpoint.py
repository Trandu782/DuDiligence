"""Integration tests for /api/v1/backtest/options and /api/v1/backtest."""

from __future__ import annotations

import math
from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import data as data_pkg
from app.api.v1.backtest.routes import clear_backtest_benchmark_cache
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
END = START + timedelta(days=259)


def _v2_bars(start: date, count: int, *, base: float, phase: float) -> list[AdjustedOHLCV]:
    rows: list[AdjustedOHLCV] = []
    for offset in range(count):
        close = base * (1.0 + 0.05 * math.sin((offset + phase) / 5.0))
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


def _index_bars(start: date, count: int) -> list[PriceBar]:
    rows: list[PriceBar] = []
    for offset in range(count):
        close = 1200.0 * (1.0 + 0.03 * math.sin(offset / 6.0))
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


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    clear_backtest_benchmark_cache()
    monkeypatch.setenv("VNOPT_DATABASE_URL", f"sqlite:///{tmp_path / 'backtest.db'}")
    monkeypatch.setenv("VNOPT_PROVIDER_ORDER", "kbs")
    get_settings.cache_clear()
    context = DataContext(
        get_settings(), http=StaticHttpClient({}), today_provider=lambda: TODAY
    )
    create_all(context.engine)
    data_pkg.set_context(context)
    with session_scope(context.session_factory) as session:
        indices = SqlIndexRepository(session)
        store = V2Store(session)
        tickers: list[TickerRecord] = []
        for code, exchange, base, phase in (
            ("AAA", "HOSE", 50_000.0, 0.0),
            ("BBB", "HOSE", 30_000.0, 2.0),
            ("CCC", "HOSE", 70_000.0, 4.0),
            ("ZZZ", "HNX", 20_000.0, 1.0),
        ):
            tickers.append(
                TickerRecord(
                    ticker=code,
                    exchange=exchange,
                    security_type="stock",
                    source="test",
                    data_as_of=TODAY,
                )
            )
            store.upsert_prices(
                code,
                _v2_bars(START, 260, base=base, phase=phase),
                price_adjustment_basis="ssi_adjusted",
                data_as_of=TODAY,
            )
        store.upsert_ticker_master(tickers)
        # Only AAA, BBB, CCC belong to VN100; ZZZ is excluded
        store.replace_membership("VN100", ["AAA", "BBB", "CCC"], as_of=TODAY, source="test")
        indices.upsert_many("VNINDEX", _index_bars(START, 260))

    with TestClient(create_app()) as test_client:
        yield test_client
    clear_backtest_benchmark_cache()
    data_pkg.set_context(None)
    get_settings.cache_clear()


def test_backtest_options_caching_and_metadata(client: TestClient) -> None:
    res = client.get("/api/v1/backtest/options")
    assert res.status_code == 200
    assert "s-maxage=43200" in res.headers["cache-control"]
    body = res.json()
    assert body["beta_universe"] == "all"
    method_ids = {m["id"] for m in body["methods"]}
    assert method_ids == {"chronological_split", "walk_forward", "block_bootstrap"}


def test_backtest_allows_non_vn100_universe_tickers(client: TestClient) -> None:
    for method_id, extra in (
        ("chronological_split", {"params": {"train_ratio": 0.70}, "max_weight": 0.50}),
        (
            "walk_forward",
            {
                "params": {"window_type": "rolling", "lookback_days": 120, "rebalance_days": 30},
                "max_weight": 0.50,
            },
        ),
        (
            "block_bootstrap",
            {
                "params": {
                    "num_paths": 120,
                    "expected_block_length": 15,
                    "horizon_days": 60,
                    "seed": 7,
                },
                "target_weights": {"AAA": 0.4, "BBB": 0.3, "ZZZ": 0.3},
            },
        ),
    ):
        res = client.post(
            "/api/v1/backtest",
            json={
                "symbols": ["AAA", "BBB", "ZZZ"],
                "start": START.isoformat(),
                "end": END.isoformat(),
                "method_id": method_id,
                **extra,
            },
        )
        assert res.status_code == 200, f"{method_id} failed: {res.text}"


def test_backtest_rejects_unknown_ticker(client: TestClient) -> None:
    res = client.post(
        "/api/v1/backtest",
        json={
            "symbols": ["AAA", "BBB", "NOPE"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "method_id": "chronological_split",
        },
    )
    assert res.status_code == 422
    assert "NOPE" in res.json()["detail"]


def test_backtest_chronological_split_db_and_precomputed(client: TestClient) -> None:
    # 1. Slim DB fallback
    res_db = client.post(
        "/api/v1/backtest",
        json={
            "symbols": ["AAA", "BBB", "CCC"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "method_id": "chronological_split",
            "params": {"train_ratio": 0.70},
            "max_weight": 0.60,
        },
    )
    assert res_db.status_code == 200
    body_db = res_db.json()
    assert body_db["kind"] == "backtest"
    assert body_db["used_precomputed_returns"] is False
    assert len(body_db["strategies"]) == 3
    assert len(body_db["baselines"]) == 2
    for strat in body_db["strategies"]:
        assert len(strat["weight_snapshots"]) == 1
        assert sum(strat["average_weights"].values()) == pytest.approx(1.0)

    # 2. Precomputed returns fast path
    dates = [(START + timedelta(days=i)).isoformat() for i in range(150)]
    data = [[0.001 * ((i % 5) - 2), -0.0005 * ((i % 3) - 1), 0.0008] for i in range(150)]
    res_pre = client.post(
        "/api/v1/backtest",
        json={
            "symbols": ["AAA", "BBB", "CCC"],
            "start": dates[0],
            "end": dates[-1],
            "method_id": "chronological_split",
            "params": {"train_ratio": 0.70},
            "max_weight": 0.60,
            "precomputed_returns": {
                "dates": dates,
                "columns": ["AAA", "BBB", "CCC"],
                "data": data,
            },
        },
    )
    assert res_pre.status_code == 200
    assert res_pre.json()["used_precomputed_returns"] is True


def test_backtest_walk_forward_and_block_bootstrap(client: TestClient) -> None:
    res_wf = client.post(
        "/api/v1/backtest",
        json={
            "symbols": ["AAA", "BBB", "CCC"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "method_id": "walk_forward",
            "params": {"window_type": "rolling", "lookback_days": 120, "rebalance_days": 30},
            "max_weight": 0.60,
        },
    )
    assert res_wf.status_code == 200
    wf_body = res_wf.json()
    assert wf_body["method_id"] == "walk_forward"
    for strat in wf_body["strategies"]:
        assert len(strat["weight_snapshots"]) == len(wf_body["rebalance_dates"])
        assert sum(strat["average_weights"].values()) == pytest.approx(1.0)

    res_boot = client.post(
        "/api/v1/backtest",
        json={
            "symbols": ["AAA", "BBB", "CCC"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "method_id": "block_bootstrap",
            "params": {
                "num_paths": 150,
                "expected_block_length": 15,
                "horizon_days": 60,
                "seed": 42,
            },
            "target_weights": {"AAA": 0.4, "BBB": 0.3, "CCC": 0.3},
        },
    )
    assert res_boot.status_code == 200
    boot_body = res_boot.json()
    assert boot_body["kind"] == "bootstrap"
    assert len(boot_body["growth_bands"]["p50"]) == 60
    assert 0.0 <= boot_body["win_rate_vs_equal_weight"] <= 1.0
    assert boot_body["symbols"] == ["AAA", "BBB", "CCC"]
    assert sum(boot_body["target_weights"].values()) == pytest.approx(1.0)
    assert sum(boot_body["equal_weights"].values()) == pytest.approx(1.0)


def test_backtest_short_window_returns_422(client: TestClient) -> None:
    short_end = START + timedelta(days=40)
    res = client.post(
        "/api/v1/backtest",
        json={
            "symbols": ["AAA", "BBB", "CCC"],
            "start": START.isoformat(),
            "end": short_end.isoformat(),
            "method_id": "chronological_split",
        },
    )
    assert res.status_code == 422


def test_block_bootstrap_custom_label_and_validation(client: TestClient) -> None:
    res = client.post(
        "/api/v1/backtest",
        json={
            "symbols": ["AAA", "ZZZ"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "method_id": "block_bootstrap",
            "params": {
                "num_paths": 120,
                "expected_block_length": 15,
                "horizon_days": 60,
                "seed": 9,
            },
            "target_weights": {"AAA": 0.65, "ZZZ": 0.35},
            "portfolio_label": "Custom Core",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["kind"] == "bootstrap"
    assert body["portfolio_label"] == "Custom Core"
    assert body["used_precomputed_returns"] is False
    assert body["symbols"] == ["AAA", "ZZZ"]

    neg_res = client.post(
        "/api/v1/backtest",
        json={
            "symbols": ["AAA", "BBB"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "method_id": "block_bootstrap",
            "target_weights": {"AAA": -0.2, "BBB": 1.2},
        },
    )
    assert neg_res.status_code == 422

    # Missing DB price bars for a known symbol should fail loudly with 422
    with session_scope(data_pkg.get_context().session_factory) as session:
        V2Store(session).upsert_ticker_master(
            [
                TickerRecord(
                    ticker="EMPTY",
                    exchange="HOSE",
                    security_type="stock",
                    source="test",
                    data_as_of=TODAY,
                )
            ]
        )
    missing_bars_res = client.post(
        "/api/v1/backtest",
        json={
            "symbols": ["AAA", "EMPTY"],
            "start": START.isoformat(),
            "end": END.isoformat(),
            "method_id": "block_bootstrap",
            "target_weights": {"AAA": 0.5, "EMPTY": 0.5},
        },
    )
    assert missing_bars_res.status_code == 422
    assert "EMPTY" in missing_bars_res.json()["detail"]
