"""DataService index backfill and V2-spot batch reader tests."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from sqlalchemy.orm import Session, sessionmaker
from support import FakeProvider, daily_bars

from data.db.base import create_all, create_engine_for, create_session_factory, session_scope
from data.db.repositories import SqlIndexRepository
from data.fallback import FallbackProvider
from data.models import PriceBar
from data.service import DataService
from data.settings import DataSettings
from data.v2.schemas import AdjustedOHLCV
from data.v2.store import V2Store

TODAY = date(2024, 1, 8)


def _settings() -> DataSettings:
    return DataSettings(
        database_url="sqlite://",
        provider_order="a,b",
        retry_attempts=1,
        circuit_breaker_failures=5,
        stale_tolerance_days=1,
    )


def _clock() -> datetime:
    return datetime(2024, 1, 8, tzinfo=UTC)


class _RangeProvider(FakeProvider):
    """FakeProvider that slices a full history by the requested ``[start, end]``."""

    def __init__(self, provider_id: str, *, bars: list[PriceBar]) -> None:
        super().__init__(provider_id)
        self._bars = bars

    def get_daily_prices(self, symbol: str, start: date, end: date) -> list[PriceBar]:
        self.calls += 1
        return [
            bar.model_copy(update={"source": self.id})
            for bar in self._bars
            if start <= bar.date <= end
        ]

    def get_index_daily(self, index_code: str, start: date, end: date) -> list[PriceBar]:
        self.calls += 1
        return [
            bar.model_copy(update={"source": self.id})
            for bar in self._bars
            if start <= bar.date <= end
        ]


@pytest.fixture
def factory(tmp_path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine_for(f"sqlite:///{tmp_path / 'sync.db'}")
    create_all(engine)
    yield create_session_factory(engine)
    engine.dispose()


def _data_service(
    factory: sessionmaker[Session], providers: list[FakeProvider]
) -> DataService:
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


def test_get_index_prices_extends_to_the_requested_start(
    factory: sessionmaker[Session],
) -> None:
    full = daily_bars(date(2023, 12, 1), 40, base=1000.0)
    provider = _RangeProvider("a", bars=full)
    service = _data_service(factory, [provider])
    with session_scope(factory) as session:
        SqlIndexRepository(session).upsert_many(
            "VNINDEX", [bar for bar in full if bar.date >= date(2024, 1, 1)]
        )

    series = service.get_index_prices("VNINDEX", start=date(2023, 12, 1), end=TODAY)

    assert series.rows[0].date == date(2023, 12, 1)
    assert series.rows[-1].date == TODAY
    with session_scope(factory) as session:
        assert SqlIndexRepository(session).earliest_date("VNINDEX") == date(2023, 12, 1)


def test_get_prices_preferring_v2_spot_batch_uses_raw_close_and_falls_back(
    factory: sessionmaker[Session],
) -> None:
    """The batch spot reader serves V2 raw closes when present and live-fetches misses."""
    live_fpt = daily_bars(date(2024, 1, 2), 7, base=1000.0, source="a")
    provider = _RangeProvider("a", bars=live_fpt)
    service = _data_service(factory, [provider])
    v2_bars = [
        AdjustedOHLCV(
            date=date(2024, 1, 2),
            open=100.0,
            high=101.0,
            low=99.0,
            close=95.0,
            close_raw=100.0,
            volume=1000,
            source="ssi_statistics",
        ),
        AdjustedOHLCV(
            date=date(2024, 1, 3),
            open=96.0,
            high=97.0,
            low=94.0,
            close=98.0,
            close_raw=103.0,
            volume=1000,
            source="ssi_statistics",
        ),
    ]
    with session_scope(factory) as session:
        V2Store(session).upsert_prices(
            "VNM", v2_bars, price_adjustment_basis="ssi_adjusted", data_as_of=TODAY
        )

    batch = service.get_prices_preferring_v2_spot_batch(
        ["VNM", "FPT"], start=date(2024, 1, 2), end=TODAY
    )

    vnm = batch["VNM"]
    assert vnm.source == "ssi_statistics"
    assert len(vnm.rows) == 2
    assert vnm.rows[0].close == pytest.approx(100.0)
    assert vnm.rows[0].adj_close == pytest.approx(95.0)
    assert vnm.rows[1].close == pytest.approx(103.0)
    assert vnm.rows[1].adj_close == pytest.approx(98.0)

    fpt = batch["FPT"]
    assert fpt.source == "a"
    assert len(fpt.rows) == 7


def test_overall_latest_price_date_reads_v2_only(factory: sessionmaker[Session]) -> None:
    service = _data_service(factory, [])
    with session_scope(factory) as session:
        V2Store(session).upsert_prices(
            "HPG",
            [
                AdjustedOHLCV(
                    date=date(2024, 1, 8),
                    open=100.0,
                    high=100.0,
                    low=100.0,
                    close=100.0,
                    close_raw=100.0,
                    volume=1000,
                    source="ssi_statistics",
                )
            ],
            price_adjustment_basis="ssi_adjusted",
            data_as_of=TODAY,
        )

    assert service.overall_latest_price_date() == date(2024, 1, 8)
