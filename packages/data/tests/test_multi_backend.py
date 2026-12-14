"""Tests for multi-backend DataContextRegistry, ContextVar routing, and cache isolation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pytest

from data.context import (
    DataContext,
    DataContextRegistry,
    UnknownBackendError,
    get_active_backend_id,
    set_context,
    use_db_backend,
)
from data.db.base import create_all, create_engine_for, create_session_factory, session_scope
from data.db.models import (
    IndexDaily,
    V2DailyPrice,
    V2Liquidity,
    V2MarketCap,
    V2SectorMap,
    V2TickerMaster,
)
from data.offline import StaticHttpClient
from data.settings import DataSettings
from data.v2.analytics.cache import clear_analytics_cache
from data.v2.analytics.service import AnalyticsRequest, AnalyticsService
from data.v2.analytics.universe_reader import load_universe_snapshot
from data.v2.precompute_schemas import TickerRecord
from data.v2.store import V2Store


def _seed_v2_db(db_path: Path, *, as_of: date, sector_name: str, close_price: float) -> None:
    engine = create_engine_for(f"sqlite:///{db_path.as_posix()}")
    create_all(engine)
    factory = create_session_factory(engine)
    d1 = date(as_of.year, as_of.month, max(1, as_of.day - 2))
    d2 = date(as_of.year, as_of.month, max(2, as_of.day - 1))
    with session_scope(factory) as session:
        for idx, ticker in enumerate(("AAA", "BBB", "CCC"), start=1):
            session.add(
                V2TickerMaster(
                    ticker=ticker,
                    exchange="HOSE",
                    name=f"Corp {ticker}",
                    security_type="stock",
                    source="test",
                    data_as_of=as_of,
                )
            )
            session.add(
                V2SectorMap(
                    ticker=ticker,
                    icb_level2_name=sector_name,
                    icb_level2_code="1000",
                    source="test",
                    as_of=as_of,
                )
            )
            session.add(
                V2Liquidity(
                    symbol_code=ticker,
                    as_of=as_of,
                    adtv_median=5_000_000_000.0,
                    adv_median=200_000.0,
                    window=20,
                    volume_basis="matched",
                    source="test",
                    data_as_of=as_of,
                )
            )
            session.add(
                V2MarketCap(
                    symbol_code=ticker,
                    as_of=as_of,
                    shares_outstanding=100_000_000,
                    market_cap=1_000_000_000_000.0,
                    basis="full",
                    source="test",
                    data_as_of=as_of,
                )
            )
            bars = (
                (d1, 10_000.0),
                (d2, close_price + idx * 100.0),
                (as_of, close_price + idx * 200.0),
            )
            for day, px in bars:
                session.add(
                    V2DailyPrice(
                        symbol_code=ticker,
                        data_as_of=as_of,
                        date=day,
                        open=px,
                        high=px,
                        low=px,
                        close_adj=px,
                        close_raw=px,
                        volume=500_000,
                        matched_volume=500_000,
                        matched_value=px * 500_000,
                        value=px * 500_000,
                        price_adjustment_basis="adjusted",
                        volume_basis="matched",
                        source="ssi_statistics",
                    )
                )
        for day, px in ((d1, 1200.0), (d2, 1210.0), (as_of, 1220.0)):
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
    engine.dispose()


def test_registry_lazy_init_never_initializes_supabase_when_r2_is_active(tmp_path: Path) -> None:
    settings = DataSettings(
        database_url="postgresql+psycopg://user:pass@unreachable.invalid:6543/postgres",
        r2_account_id="acct123",
        r2_bucket="vnopt-db",
        r2_access_key_id="ak",
        r2_secret_access_key="sk",
        r2_cache_dir=str(tmp_path / "r2"),
        default_db_backend="",
    )
    assert settings.configured_backends() == ["cloudflare_r2", "supabase"]
    assert settings.resolved_default_backend() == "cloudflare_r2"

    registry = DataContextRegistry(settings)
    try:
        r2_ctx = registry.get()
        assert r2_ctx.backend_id == "cloudflare_r2"
        assert r2_ctx.read_only is True
        # Supabase context was NEVER created (zero Postgres connections/egress)
        assert "supabase" not in registry.initialized_backends()

        backends = registry.list_backends()
        assert [b.id for b in backends] == ["cloudflare_r2", "supabase"]
        assert "supabase" not in registry.initialized_backends()

        with pytest.raises(UnknownBackendError):
            registry.get("nonexistent")
    finally:
        registry.reset()


def test_r2_only_mode_collapses_configured_backends(tmp_path: Path) -> None:
    settings = DataSettings(
        r2_account_id="acct123",
        r2_bucket="vnopt-db",
        r2_access_key_id="ak",
        r2_secret_access_key="sk",
        r2_cache_dir=str(tmp_path / "r2"),
    )
    assert settings.configured_backends() == ["cloudflare_r2"]
    assert settings.resolved_default_backend() == "cloudflare_r2"


def test_read_only_data_service_skips_implicit_writes(tmp_path: Path) -> None:
    db_path = tmp_path / "ro.db"
    engine = create_engine_for(f"sqlite:///{db_path.as_posix()}")
    create_all(engine)
    engine.dispose()

    settings = DataSettings(database_url=f"sqlite:///file:{db_path.as_posix()}?mode=ro&immutable=1&uri=true")
    ctx = DataContext(
        settings,
        http=StaticHttpClient({}),
        backend_id="cloudflare_r2",
        read_only=True,
    )
    try:
        # Must NOT attempt to write reference symbols, constituents, prices, or indexes
        assert ctx.service.list_symbols() == []
        assert ctx.service.get_index_constituents("VN30") == []
        series = ctx.service.get_prices("VNM", ensure=True)
        assert series.rows == []
        idx_series = ctx.service.get_index_prices("VNINDEX")
        assert idx_series.rows == []
    finally:
        if ctx.engine is not None:
            ctx.engine.dispose()


def test_contextvar_isolation_across_concurrent_threads(tmp_path: Path) -> None:
    db_a = tmp_path / "a.db"
    db_b = tmp_path / "b.db"
    for path, sym in ((db_a, "AAA"), (db_b, "BBB")):
        eng = create_engine_for(f"sqlite:///{path.as_posix()}")
        create_all(eng)
        fac = create_session_factory(eng)
        with session_scope(fac) as s:
            V2Store(s).upsert_ticker_master(
                [
                    TickerRecord(
                        ticker=sym,
                        exchange="HOSE",
                        source="test",
                        data_as_of=date(2026, 12, 4),
                    )
                ]
            )
        eng.dispose()

    registry = DataContextRegistry(
        DataSettings(database_url=f"sqlite:///{db_a.as_posix()}")
    )
    # Inject two backends into the registry for concurrency verification
    ctx_a = DataContext(
        DataSettings(database_url=f"sqlite:///{db_a.as_posix()}"),
        http=StaticHttpClient({}),
        backend_id="cloudflare_r2",
        read_only=True,
    )
    ctx_b = DataContext(
        DataSettings(database_url=f"sqlite:///{db_b.as_posix()}"),
        http=StaticHttpClient({}),
        backend_id="supabase",
        read_only=False,
    )
    registry.register_for_test("cloudflare_r2", ctx_a)
    registry.register_for_test("supabase", ctx_b)

    def _worker(backend: str) -> tuple[str, list[str]]:
        with use_db_backend(backend):
            active = get_active_backend_id()
            codes = [s.code for s in registry.get(active).service.list_symbols()]
            return active, codes

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            f_a = pool.submit(_worker, "cloudflare_r2")
            f_b = pool.submit(_worker, "supabase")
            assert f_a.result() == ("cloudflare_r2", ["AAA"])
            assert f_b.result() == ("supabase", ["BBB"])
    finally:
        registry.reset()
        set_context(None)


def test_analytics_and_universe_caches_are_isolated_across_backends_with_same_as_of(
    tmp_path: Path,
) -> None:
    clear_analytics_cache()
    same_day = date(2026, 12, 4)
    db_r2 = tmp_path / "r2.db"
    db_pg = tmp_path / "pg.db"
    _seed_v2_db(db_r2, as_of=same_day, sector_name="R2_Sector", close_price=20_000.0)
    _seed_v2_db(db_pg, as_of=same_day, sector_name="Supa_Sector", close_price=30_000.0)

    class _TaggedFactory:
        def __init__(self, inner, backend_id: str, version: str) -> None:  # type: ignore[no-untyped-def]
            self._inner = inner
            self.backend_id = backend_id
            self.snapshot_version = version
            self.cache_key = (backend_id, version)

        def __call__(self):  # type: ignore[no-untyped-def]
            return self._inner()

    eng_r2 = create_engine_for(f"sqlite:///{db_r2.as_posix()}")
    eng_pg = create_engine_for(f"sqlite:///{db_pg.as_posix()}")
    fac_r2 = _TaggedFactory(create_session_factory(eng_r2), "cloudflare_r2", "v1")
    fac_pg = _TaggedFactory(create_session_factory(eng_pg), "supabase", "live")
    try:
        snap_r2 = load_universe_snapshot(fac_r2)  # type: ignore[arg-type]
        snap_pg = load_universe_snapshot(fac_pg)  # type: ignore[arg-type]
        assert snap_r2.rows[0].sector == "R2_Sector"
        assert snap_pg.rows[0].sector == "Supa_Sector"

        req = AnalyticsRequest(timeframe="1Y", benchmark="VNINDEX", liquidity_preset="all_stocks")
        p_r2, hit_r2_1, _ = AnalyticsService(fac_r2).build_cached(req)  # type: ignore[arg-type]
        p_pg, hit_pg_1, _ = AnalyticsService(fac_pg).build_cached(req)  # type: ignore[arg-type]
        assert hit_r2_1 is False
        assert hit_pg_1 is False
        assert p_r2.groups[0].index.group == "R2_Sector"
        assert p_pg.groups[0].index.group == "Supa_Sector"

        # Second call hits each backend's own cached entry without cross-contamination
        p_r2_cached, hit_r2_2, _ = AnalyticsService(fac_r2).build_cached(req)  # type: ignore[arg-type]
        p_pg_cached, hit_pg_2, _ = AnalyticsService(fac_pg).build_cached(req)  # type: ignore[arg-type]
        assert hit_r2_2 is True
        assert hit_pg_2 is True
        assert p_r2_cached.groups[0].index.group == "R2_Sector"
        assert p_pg_cached.groups[0].index.group == "Supa_Sector"
    finally:
        clear_analytics_cache()
        eng_r2.dispose()
        eng_pg.dispose()
