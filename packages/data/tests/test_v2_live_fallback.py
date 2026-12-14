"""Unit tests for PR #2: V2-only freshness and Option B in-memory live fallback."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker
from support import FakeProvider, daily_bars

from data.db.base import create_all, create_engine_for, create_session_factory, session_scope
from data.errors import NetworkError
from data.fallback import FallbackProvider
from data.models import PriceBar
from data.service import DataService
from data.settings import DataSettings
from data.v2.precompute_schemas import TickerRecord
from data.v2.schemas import AdjustedOHLCV
from data.v2.store import V2Store

TODAY = date(2024, 1, 8)


class _CountingProvider(FakeProvider):
    """FakeProvider that counts get_daily_prices calls per symbol."""

    def __init__(
        self,
        provider_id: str,
        *,
        bars_by_symbol: dict[str, list[PriceBar]] | None = None,
        fail_symbols: set[str] | None = None,
    ) -> None:
        super().__init__(provider_id)
        self._bars_by_symbol = bars_by_symbol or {}
        self._fail_symbols = fail_symbols or set()
        self.calls: list[str] = []

    def get_daily_prices(self, symbol: str, start: date, end: date) -> list[PriceBar]:
        code = symbol.upper()
        self.calls.append(code)
        if code in self._fail_symbols:
            raise NetworkError(f"upstream down for {code}", provider=self.id)
        return [
            bar
            for bar in self._bars_by_symbol.get(code, [])
            if start <= bar.date <= end
        ]


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine_for(f"sqlite:///{(tmp_path / 'live_fb.db').as_posix()}")
    create_all(engine)
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


def _make_service(
    factory: sessionmaker[Session],
    providers: list[FakeProvider],
    *,
    read_only: bool = False,
    clock: list[float] | None = None,
    ttl: float = 300.0,
) -> DataService:
    settings = DataSettings(provider_order=",".join(p.id for p in providers) or "kbs")
    fallback = FallbackProvider(providers, settings=settings)
    now_box = clock if clock is not None else [1000.0]
    return DataService(
        session_factory=factory,
        fallback=fallback,
        settings=settings,
        today_provider=lambda: TODAY,
        read_only=read_only,
        monotonic=lambda: now_box[0],
        live_fallback_ttl_seconds=ttl,
    )


def _v2_bar(day: date, *, close_adj: float, close_raw: float) -> AdjustedOHLCV:
    return AdjustedOHLCV(
        date=day,
        open=close_raw,
        high=close_raw,
        low=close_raw,
        close=close_adj,
        close_raw=close_raw,
        volume=100_000,
        value=100_000 * close_raw,
        source="ssi_statistics",
    )


def test_v2_hit_skips_live_provider(factory: sessionmaker[Session]) -> None:
    """(a) Symbols present in v2_daily_prices never call the live provider."""
    with session_scope(factory) as session:
        V2Store(session).upsert_prices(
            "VNM",
            [_v2_bar(TODAY, close_adj=48_000.0, close_raw=50_000.0)],
            price_adjustment_basis="ssi_adjusted",
            data_as_of=TODAY,
        )
    provider = _CountingProvider("kbs", bars_by_symbol={"VNM": daily_bars(TODAY, 1, base=999.0)})
    service = _make_service(factory, [provider])

    batch = service.get_prices_preferring_v2_spot_batch(["VNM"], recent_days=30)

    assert provider.calls == []
    assert batch["VNM"].source == "ssi_statistics"
    assert batch["VNM"].rows[-1].close == pytest.approx(50_000.0)


def test_v2_miss_fetches_in_memory_without_db_writes_including_read_only(
    tmp_path: Path,
) -> None:
    """(b) Missing V2 ticker is fetched in memory with zero DB writes even on read_only=True."""
    db_path = tmp_path / "ro_live.db"
    rw_engine = create_engine_for(f"sqlite:///{db_path.as_posix()}")
    create_all(rw_engine)
    rw_factory = create_session_factory(rw_engine)
    with session_scope(rw_factory) as session:
        V2Store(session).upsert_prices(
            "VNM",
            [_v2_bar(TODAY, close_adj=50_000.0, close_raw=50_000.0)],
            price_adjustment_basis="ssi_adjusted",
            data_as_of=TODAY,
        )
    rw_engine.dispose()

    ro_engine = create_engine_for(
        f"sqlite:///file:{db_path.as_posix()}?mode=ro&immutable=1&uri=true"
    )
    ro_factory = create_session_factory(ro_engine)
    tail_bars = daily_bars(TODAY - timedelta(days=4), 5, base=12_500.0, source="kbs")
    provider = _CountingProvider("kbs", bars_by_symbol={"TAIL": tail_bars})
    service = _make_service(ro_factory, [provider], read_only=True)
    try:
        batch = service.get_prices_preferring_v2_spot_batch(["VNM", "TAIL"], recent_days=30)
        assert provider.calls == ["TAIL"]
        assert batch["VNM"].source == "ssi_statistics"
        assert batch["TAIL"].status == "ok"
        assert batch["TAIL"].source == "kbs"
        assert batch["TAIL"].rows[-1].close == pytest.approx(tail_bars[-1].close)

        # Verify zero writes to V2 tables either (read-only DB stayed untouched).
        with session_scope(ro_factory) as session:
            assert V2Store(session).get_prices("TAIL") == []
            assert V2Store(session).count_ticker_master() == 0
    finally:
        ro_engine.dispose()


def test_live_provider_failure_degrades_gracefully(factory: sessionmaker[Session]) -> None:
    """(c) Upstream provider failure returns empty/missing without breaking V2 siblings."""
    with session_scope(factory) as session:
        V2Store(session).upsert_prices(
            "VNM",
            [_v2_bar(TODAY, close_adj=50_000.0, close_raw=50_000.0)],
            price_adjustment_basis="ssi_adjusted",
            data_as_of=TODAY,
        )
    provider = _CountingProvider("kbs", fail_symbols={"DEAD", "DEAD2"})
    service = _make_service(factory, [provider], read_only=True)

    batch = service.get_prices_preferring_v2_spot_batch(["VNM", "DEAD", "DEAD2"], recent_days=30)

    assert batch["VNM"].status == "ok"
    assert batch["VNM"].rows[-1].close == pytest.approx(50_000.0)
    for code in ("DEAD", "DEAD2"):
        assert batch[code].status == "missing"
        assert batch[code].rows == []
        assert batch[code].warnings


def test_live_fallback_ttl_cache_avoids_duplicate_provider_calls(
    factory: sessionmaker[Session],
) -> None:
    """(d) Repeated requests hit the per-process TTL cache until expiry or clear_caches()."""
    clock = [1000.0]
    tail_bars = daily_bars(TODAY - timedelta(days=2), 3, base=15_000.0, source="kbs")
    provider = _CountingProvider("kbs", bars_by_symbol={"TAIL": tail_bars})
    service = _make_service(factory, [provider], clock=clock, ttl=60.0)

    first = service.get_prices_preferring_v2_spot_batch(["TAIL"], recent_days=30)
    clock[0] += 30.0
    second = service.get_prices_preferring_v2_spot_batch(["TAIL"], recent_days=30)

    assert provider.calls == ["TAIL"]
    assert first["TAIL"].rows == second["TAIL"].rows

    # Advance past TTL -> refetches.
    clock[0] += 35.0
    service.get_prices_preferring_v2_spot_batch(["TAIL"], recent_days=30)
    assert provider.calls == ["TAIL", "TAIL"]

    # Explicit clear_caches() invalidates immediately.
    service.clear_caches()
    service.get_prices_preferring_v2_spot_batch(["TAIL"], recent_days=30)
    assert provider.calls == ["TAIL", "TAIL", "TAIL"]


def test_freshness_and_latest_date_read_v2_only(
    factory: sessionmaker[Session],
) -> None:
    """Freshness and overall_latest_price_date read v2_daily_prices only."""
    with session_scope(factory) as session:
        V2Store(session).upsert_prices(
            "VNM",
            [_v2_bar(TODAY - timedelta(days=3), close_adj=50_000.0, close_raw=50_000.0)],
            price_adjustment_basis="ssi_adjusted",
            data_as_of=TODAY,
        )
    service = _make_service(factory, [])

    assert service.overall_latest_price_date() == TODAY - timedelta(days=3)
    freshness = service.data_freshness()
    assert freshness.latest_date == TODAY - timedelta(days=3)
    assert freshness.primary == "ssi_statistics"


def test_get_quality_uses_v2_and_in_memory_fallback(factory: sessionmaker[Session]) -> None:
    """get_quality reads v2_daily_prices and falls back to live provider in memory."""
    with session_scope(factory) as session:
        V2Store(session).upsert_ticker_master(
            [
                TickerRecord(
                    ticker="TAIL",
                    exchange="HOSE",
                    security_type="stock",
                    source="test",
                    data_as_of=TODAY,
                )
            ]
        )
    tail_bars = daily_bars(TODAY - timedelta(days=4), 5, base=20_000.0, source="kbs")
    provider = _CountingProvider("kbs", bars_by_symbol={"TAIL": tail_bars})
    service = _make_service(factory, [provider], read_only=True)

    report = service.get_quality("TAIL")
    assert report.ok is True
    assert "price_limit_move" in report.checks_run
    with session_scope(factory) as session:
        assert V2Store(session).get_prices("TAIL") == []
