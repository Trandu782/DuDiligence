"""Unit tests for V2 metadata reads in DataService (PR #1 V1-to-V2 cleanup)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from data.benchmarks import BENCHMARK_BY_CODE, BENCHMARKS
from data.db.base import create_all, create_engine_for, create_session_factory, session_scope
from data.fallback import FallbackProvider
from data.seed import SEED_SOURCE, seed_constituents, seed_symbols
from data.service import DataService
from data.settings import DataSettings
from data.v2.precompute import ARCHIVED_V2_BENCHMARKS, V2_BENCHMARKS
from data.v2.precompute_schemas import TickerRecord
from data.v2.store import V2Store

TODAY = date(2026, 12, 14)


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine_for(f"sqlite:///{(tmp_path / 'v2_meta.db').as_posix()}")
    create_all(engine)
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


def _service(factory: sessionmaker[Session], *, read_only: bool = False) -> DataService:
    settings = DataSettings()
    fallback = FallbackProvider([], settings=settings)
    return DataService(
        session_factory=factory,
        fallback=fallback,
        settings=settings,
        today_provider=lambda: TODAY,
        read_only=read_only,
    )


def test_symbol_readers_use_v2_ticker_master(
    factory: sessionmaker[Session],
) -> None:
    """list_symbols, get_symbol, and get_symbols_batch read v2_ticker_master."""
    with session_scope(factory) as session:
        V2Store(session).upsert_ticker_master(
            [
                TickerRecord(
                    ticker="FPT",
                    exchange="HOSE",
                    name="FPT Corp",
                    security_type="stock",
                    source="ssi_statistics",
                    data_as_of=TODAY,
                ),
                TickerRecord(
                    ticker="PVS",
                    exchange="HNX",
                    name="PTSC",
                    security_type="stock",
                    source="ssi_statistics",
                    data_as_of=TODAY,
                ),
                TickerRecord(
                    ticker="ACV",
                    exchange="UPCOM",
                    name="ACV",
                    security_type="stock",
                    source="ssi_statistics",
                    data_as_of=TODAY,
                ),
            ]
        )

    service = _service(factory)

    all_symbols = service.list_symbols()
    assert [s.code for s in all_symbols] == ["ACV", "FPT", "PVS"]
    assert all(s.source == "ssi_statistics" for s in all_symbols)

    hnx = service.list_symbols("hnx")
    assert [s.code for s in hnx] == ["PVS"]

    fpt = service.get_symbol("fpt")
    assert fpt is not None
    assert fpt.code == "FPT"
    assert fpt.exchange == "HOSE"
    assert fpt.name == "FPT Corp"
    assert fpt.type == "stock"
    assert fpt.source == "ssi_statistics"
    assert service.get_symbol("V1ONLY") is None

    batch = service.get_symbols_batch(["fpt", "PVS", "V1ONLY", "FPT"])
    assert set(batch.keys()) == {"FPT", "PVS"}
    assert batch["PVS"].exchange == "HNX"


def test_list_symbols_cold_start_seeds_v2_ticker_master_only(
    factory: sessionmaker[Session],
) -> None:
    """Empty writable DB seeds v2_ticker_master without writing V1 symbols."""
    service = _service(factory, read_only=False)
    listed = service.list_symbols()
    assert len(listed) == len(seed_symbols())
    assert {s.source for s in listed} == {SEED_SOURCE}

    with session_scope(factory) as session:
        assert V2Store(session).count_ticker_master() == len(seed_symbols())


def test_index_constituents_reads_v2_membership_and_derives_board_indices(
    factory: sessionmaker[Session],
) -> None:
    """VN30/VN100 read v2_index_membership; board indices derive from v2_ticker_master."""
    with session_scope(factory) as session:
        store = V2Store(session)
        store.replace_membership("VN30", ["VCB", "FPT"], as_of=TODAY, source="kbs")
        store.replace_membership("VN100", ["VCB", "FPT", "HPG"], as_of=TODAY, source="kbs")
        store.upsert_ticker_master(
            [
                TickerRecord(
                    ticker="FPT", exchange="HOSE", source="ssi_statistics", data_as_of=TODAY
                ),
                TickerRecord(
                    ticker="VCB", exchange="HOSE", source="ssi_statistics", data_as_of=TODAY
                ),
                TickerRecord(
                    ticker="PVS", exchange="HNX", source="ssi_statistics", data_as_of=TODAY
                ),
                TickerRecord(
                    ticker="ACV", exchange="UPCOM", source="ssi_statistics", data_as_of=TODAY
                ),
            ]
        )

    service = _service(factory)
    assert service.get_index_constituents("VN30") == ["FPT", "VCB"]
    assert service.get_index_constituents("vn100") == ["FPT", "HPG", "VCB"]
    assert service.get_index_constituents("VNINDEX") == ["FPT", "VCB"]
    assert service.get_index_constituents("HNXINDEX") == ["PVS"]
    assert service.get_index_constituents("UPCOMINDEX") == ["ACV"]


def test_index_constituents_cold_start_seeds_v2_membership_only(
    factory: sessionmaker[Session],
) -> None:
    """Empty v2_index_membership falls back to seed_constituents without writing V1."""
    service = _service(factory, read_only=False)
    vn30 = service.get_index_constituents("VN30")
    assert vn30 == sorted(seed_constituents("VN30"))

    with session_scope(factory) as session:
        assert V2Store(session).get_membership("VN30") == sorted(seed_constituents("VN30"))


def test_v2_benchmarks_cover_all_risk_benchmarks() -> None:
    """Every active benchmark is synced by V2 precompute; discontinued ones are archived."""
    active_codes = {b.code for b in BENCHMARKS if b.discontinued_after is None}
    discontinued = {b.code: b.discontinued_after for b in BENCHMARKS if b.discontinued_after}
    assert active_codes <= set(V2_BENCHMARKS)
    assert discontinued == ARCHIVED_V2_BENCHMARKS
    assert "HNXINDEX" not in V2_BENCHMARKS
    assert BENCHMARK_BY_CODE["HNXINDEX"].discontinued_after == date(2026, 12, 23)
    assert BENCHMARK_BY_CODE["UPCOMINDEX"].discontinued_after is None
    assert "VN100" in V2_BENCHMARKS
