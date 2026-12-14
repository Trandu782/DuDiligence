"""Tests for runtime database backend routing, middleware headers, and read-only guards."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import data as data_pkg
from app.api.v1.backtest.routes import clear_backtest_benchmark_cache
from app.main import create_app
from data.context import DataContext, get_registry, reset_registry
from data.db.base import create_all, session_scope
from data.db.models import IndexDaily, V2DailyPrice, V2TickerMaster
from data.offline import StaticHttpClient
from data.settings import DataSettings, get_settings

STRONG_TOKEN = "a" * 32


def _seed_backend_db(
    db_path: Path, *, ticker: str, index_close: float, price_date: date
) -> DataContext:
    settings = DataSettings(database_url=f"sqlite:///{db_path.as_posix()}")
    ctx = DataContext(
        settings,
        http=StaticHttpClient({}),
        today_provider=lambda: price_date,
        backend_id="supabase",
        read_only=False,
    )
    create_all(ctx.engine)
    with session_scope(ctx.session_factory) as session:
        session.add(
            V2TickerMaster(
                ticker=ticker,
                exchange="HOSE",
                name=f"Corp {ticker}",
                security_type="stock",
                source="test",
                data_as_of=price_date,
            )
        )
        session.add(
            V2DailyPrice(
                symbol_code=ticker,
                data_as_of=price_date,
                date=price_date,
                open=10_000.0,
                high=10_000.0,
                low=10_000.0,
                close_adj=10_000.0,
                close_raw=10_000.0,
                volume=100_000,
                matched_volume=100_000,
                matched_value=1_000_000_000.0,
                value=1_000_000_000.0,
                price_adjustment_basis="adjusted",
                volume_basis="matched",
                source="ssi_statistics",
            )
        )
        for offset, px in ((2, index_close - 20.0), (1, index_close - 10.0), (0, index_close)):
            day = date(price_date.year, price_date.month, price_date.day - offset)
            session.add(
                IndexDaily(
                    index_code="VNINDEX",
                    date=day,
                    open=px,
                    high=px,
                    low=px,
                    close=px,
                    adj_close=px,
                    volume=1_000_000,
                    value=1_000_000_000.0,
                    source="vci",
                )
            )
    return ctx


@pytest.fixture
def dual_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("VNOPT_REFRESH_TOKEN", STRONG_TOKEN)
    monkeypatch.setenv("VNOPT_RATE_LIMIT_ENABLED", "false")
    monkeypatch.setenv("R2_ACCOUNT_ID", "acct123")
    monkeypatch.setenv("R2_BUCKET", "vnopt-db")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "ak")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "sk")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:pass@unreachable.invalid:6543/postgres")
    monkeypatch.setenv("VNOPT_DEFAULT_DB_BACKEND", "cloudflare_r2")
    get_settings.cache_clear()
    data_pkg.set_context(None)
    reset_registry()
    clear_backtest_benchmark_cache()

    r2_db = tmp_path / "r2.db"
    pg_db = tmp_path / "pg.db"
    as_of = date(2026, 12, 4)

    r2_ctx = _seed_backend_db(r2_db, ticker="R2SYM", index_close=1300.0, price_date=as_of)
    r2_ctx.backend_id = "cloudflare_r2"
    r2_ctx.read_only = True
    r2_ctx.service._read_only = True

    pg_ctx = _seed_backend_db(pg_db, ticker="PGSYM", index_close=1500.0, price_date=as_of)
    pg_ctx.backend_id = "supabase"
    pg_ctx.read_only = False

    registry = get_registry()
    registry.register_for_test("cloudflare_r2", r2_ctx)
    registry.register_for_test("supabase", pg_ctx)

    with TestClient(create_app()) as test_client:
        yield test_client

    clear_backtest_benchmark_cache()
    reset_registry()
    data_pkg.set_context(None)
    get_settings.cache_clear()


def test_list_backends_and_header_routing(dual_client: TestClient) -> None:
    resp = dual_client.get("/api/v1/data/backends")
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    assert body["default_backend"] == "cloudflare_r2"
    assert body["active_backend"] == "cloudflare_r2"
    assert [b["id"] for b in body["backends"]] == ["cloudflare_r2", "supabase"]

    # Default routes to cloudflare_r2
    sym_r2 = dual_client.get("/api/v1/symbols")
    assert sym_r2.status_code == 200
    assert sym_r2.headers.get("x-database-backend-active") == "cloudflare_r2"
    assert "x-database-backend" in sym_r2.headers.get("vary", "").lower()
    # Dual-backend mode prevents shared CDN caching
    assert "private" in sym_r2.headers.get("cache-control", "")
    assert [s["code"] for s in sym_r2.json()["symbols"]] == ["R2SYM"]

    # Explicit header routes to supabase
    sym_pg = dual_client.get(
        "/api/v1/symbols", headers={"X-Database-Backend": "supabase"}
    )
    assert sym_pg.status_code == 200
    assert sym_pg.headers.get("x-database-backend-active") == "supabase"
    assert "private" in sym_pg.headers.get("cache-control", "")
    assert [s["code"] for s in sym_pg.json()["symbols"]] == ["PGSYM"]

    # Freshness reports active backend
    fresh = dual_client.get(
        "/api/v1/data/freshness", headers={"X-Database-Backend": "supabase"}
    )
    assert fresh.status_code == 200
    assert fresh.json()["backend"] == "supabase"


def test_unknown_backend_header_returns_400(dual_client: TestClient) -> None:
    resp = dual_client.get(
        "/api/v1/symbols", headers={"X-Database-Backend": "mystery_db"}
    )
    assert resp.status_code == 400
    assert resp.headers.get("cache-control") == "no-store"
    assert "mystery_db" in resp.json()["detail"]


def test_legacy_v1_write_endpoints_removed(
    dual_client: TestClient,
) -> None:
    headers = {"Authorization": f"Bearer {STRONG_TOKEN}"}
    assert dual_client.post("/api/v1/data/refresh", headers=headers).status_code == 404
    assert (
        dual_client.post(
            "/api/v1/data/backfill", headers=headers, json={"symbols": ["VNM"]}
        ).status_code
        == 404
    )


def test_backtest_benchmark_cache_isolated_across_backends(
    dual_client: TestClient,
) -> None:
    from app.api.v1.backtest.routes import _get_cached_benchmark
    from data.context import get_context, use_db_backend

    as_of = date(2026, 12, 4)
    start = date(2026, 12, 2)
    with use_db_backend("cloudflare_r2"):
        s_r2 = _get_cached_benchmark(get_context().service, "VNINDEX", start, as_of, as_of)
    with use_db_backend("supabase"):
        s_pg = _get_cached_benchmark(get_context().service, "VNINDEX", start, as_of, as_of)

    assert s_r2.rows[-1].close == 1300.0
    assert s_pg.rows[-1].close == 1500.0
