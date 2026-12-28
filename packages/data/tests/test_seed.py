"""Built-in reference seed and its offline cold-start fallback wiring."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from sqlalchemy.orm import Session, sessionmaker
from support import FakeProvider

from data.db.base import create_all, create_engine_for, create_session_factory, session_scope
from data.errors import NetworkError
from data.fallback import FallbackProvider
from data.seed import SEED_SOURCE, seed_constituents, seed_symbols
from data.service import DataService
from data.settings import DataSettings
from data.v2.precompute_schemas import TickerRecord
from data.v2.store import V2Store

TODAY = date(2024, 1, 8)


def _settings() -> DataSettings:
    return DataSettings(
        database_url="sqlite://",
        provider_order="a",
        retry_attempts=1,
        circuit_breaker_failures=5,
    )


def _clock() -> datetime:
    return datetime(2024, 1, 8, tzinfo=UTC)


@pytest.fixture
def factory(tmp_path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine_for(f"sqlite:///{tmp_path / 'seed.db'}")
    create_all(engine)
    yield create_session_factory(engine)
    engine.dispose()


def _service(factory: sessionmaker[Session], providers: list[FakeProvider]) -> DataService:
    settings = _settings()
    fallback = FallbackProvider(
        providers,
        settings=settings,
        order=[provider.id for provider in providers],
        clock=_clock,
        sleeper=lambda _seconds: None,
        today_provider=lambda: TODAY,
    )
    return DataService(
        session_factory=factory,
        fallback=fallback,
        settings=settings,
        today_provider=lambda: TODAY,
    )


def _failing_provider() -> FakeProvider:
    return FakeProvider("a", error=NetworkError("down", provider="a"), always_fail=True)


def test_seed_snapshot_is_unique_and_covers_vn30() -> None:
    all_symbols = seed_symbols()
    codes = [info.code for info in all_symbols]
    assert len(codes) == len(set(codes))
    assert {info.exchange for info in all_symbols} == {"HOSE", "UPCOM"}
    assert all(info.source == SEED_SOURCE for info in all_symbols)
    hose_codes = {info.code for info in seed_symbols("HOSE")}
    assert {"PVS", "SHS", "IDC"} <= hose_codes
    assert seed_symbols("HNX") == []
    assert seed_symbols("upcom") == seed_symbols("UPCOM")
    assert 0 < len(seed_symbols("UPCOM")) < len(all_symbols)

    vn30 = seed_constituents("VN30")
    assert len(vn30) == 30
    assert set(vn30) <= set(codes)
    assert seed_constituents("VNINDEX") == []


def test_seed_never_overwrites_existing_v2_data(factory: sessionmaker[Session]) -> None:
    with session_scope(factory) as session:
        store = V2Store(session)
        store.upsert_ticker_master(
            [
                TickerRecord(
                    ticker="XYZ",
                    exchange="HOSE",
                    source="ssi_statistics",
                    data_as_of=TODAY,
                )
            ]
        )
        store.replace_membership("VN30", ["XYZ"], as_of=TODAY, source="kbs")

    service = _service(factory, [_failing_provider()])
    assert [s.code for s in service.list_symbols()] == ["XYZ"]
    assert service.get_index_constituents("VN30") == ["XYZ"]


def test_data_service_list_symbols_seeds_offline(factory: sessionmaker[Session]) -> None:
    service = _service(factory, [_failing_provider()])

    symbols = service.list_symbols()
    assert len(symbols) == len(seed_symbols())
    hose = service.list_symbols("HOSE")
    assert {info.exchange for info in hose} == {"HOSE"}
    assert {info.source for info in hose} == {SEED_SOURCE}
