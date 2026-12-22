"""Unit tests for the FastAPI intraday routes (feature flag, filters, sorting, cooldown)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from data.calendar import VIETNAM_UTC_OFFSET
from data.v2.intraday.config import IntradaySettings
from data.v2.intraday.poller import IntradayPoller
from data.v2.intraday.providers.failover import FailoverIntradayProvider
from data.v2.intraday.schemas import RawIntradayIndexQuote, RawIntradayQuote
from data.v2.intraday.symbol_set import SymbolMeta, UniverseSymbolSet


class _FakeBoardProvider:
    provider_id = "vps"

    def __init__(
        self,
        quotes: list[RawIntradayQuote],
        indices: list[RawIntradayIndexQuote] | None = None,
        *,
        fail_indices: bool = False,
    ) -> None:
        self._quotes = quotes
        self._indices = indices if indices is not None else []
        self.fail_indices = fail_indices
        self.call_count = 0
        self.index_call_count = 0

    async def fetch_batch(
        self,
        symbols: Sequence[str],
        *,
        exchanges: frozenset[str] = frozenset({"HOSE"}),
    ) -> list[RawIntradayQuote]:
        del symbols, exchanges
        self.call_count += 1
        return list(self._quotes)

    async def fetch_indices(self) -> list[RawIntradayIndexQuote]:
        self.index_call_count += 1
        if self.fail_indices:
            raise RuntimeError("index upstream unavailable")
        return list(self._indices)


def _sample_quotes() -> list[RawIntradayQuote]:
    return [
        RawIntradayQuote(
            symbol="VCB",
            ref_price=48650,
            ceiling_price=52000,
            floor_price=45250,
            last_price=49500,
            matched_volume=500,
            total_volume=2_000_000,
            total_value=99_000_000_000,
            high_price=49700,
            low_price=48700,
            avg_price=49500,
            foreign_buy_vol=300_000,
            foreign_sell_vol=100_000,
        ),
        RawIntradayQuote(
            symbol="FPT",
            ref_price=130000,
            ceiling_price=139100,
            floor_price=120900,
            last_price=128000,
            matched_volume=200,
            total_volume=1_000_000,
            total_value=128_000_000_000,
            high_price=130500,
            low_price=127500,
            avg_price=128000,
            foreign_buy_vol=50_000,
            foreign_sell_vol=150_000,
        ),
        RawIntradayQuote(
            symbol="PVS",
            ref_price=40000,
            ceiling_price=44000,
            floor_price=36000,
            last_price=41200,
            matched_volume=100,
            total_volume=500_000,
            total_value=20_600_000_000,
            high_price=41500,
            low_price=40000,
            avg_price=41200,
            foreign_buy_vol=10_000,
            foreign_sell_vol=10_000,
        ),
    ]


def _sample_indices() -> list[RawIntradayIndexQuote]:
    return [
        RawIntradayIndexQuote(
            code="UPCOMINDEX",
            value=119.48,
            ref_value=119.24,
            change=0.24,
            change_pct=0.20,
            total_volume=26_110_373,
            total_value=456_039_984_000.0,
            advancers=98,
            decliners=89,
            unchanged=75,
        ),
        RawIntradayIndexQuote(
            code="VNINDEX",
            value=1662.02,
            ref_value=1660.10,
            change=1.92,
            change_pct=0.12,
            high=1679.17,
            low=1646.60,
            total_volume=559_534_683,
            total_value=12_743_245_033_000.0,
            advancers=155,
            decliners=161,
            unchanged=65,
        ),
        RawIntradayIndexQuote(
            code="VN30",
            value=1765.40,
            ref_value=1755.96,
            change=9.44,
            change_pct=0.54,
            total_volume=232_533_310,
            total_value=6_958_251_388_000.0,
            advancers=16,
            decliners=8,
            unchanged=6,
        ),
        RawIntradayIndexQuote(
            code="HNXINDEX",
            value=228.32,
            ref_value=226.83,
            change=1.49,
            change_pct=0.66,
            total_volume=48_868_475,
            total_value=623_383_212_000.0,
            advancers=48,
            decliners=61,
            unchanged=66,
        ),
    ]


def _sample_universe() -> UniverseSymbolSet:
    return UniverseSymbolSet.from_metas(
        [
            SymbolMeta(
                symbol="VCB",
                exchange="HOSE",
                sector="Banks",
                market_cap=500_000_000_000_000.0,
                is_vn30=True,
            ),
            SymbolMeta(
                symbol="FPT",
                exchange="HOSE",
                sector="Technology",
                market_cap=200_000_000_000_000.0,
                is_vn30=True,
            ),
            SymbolMeta(
                symbol="PVS",
                exchange="HNX",
                sector="Oil & Gas",
                market_cap=15_000_000_000_000.0,
                is_vn30=False,
            ),
        ]
    )


def test_intraday_disabled_returns_clean_status_and_503_for_data_routes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTRADAY_BETA_ENABLED", "false")
    monkeypatch.setenv("VNOPT_RATE_LIMIT_ENABLED", "false")

    app = create_app()
    with TestClient(app) as client:
        status_resp = client.get("/api/v1/intraday/status")
        assert status_resp.status_code == 200
        body = status_resp.json()
        assert body["enabled"] is False
        assert body["ticker_count"] == 0
        assert body["provider_used"] is None
        assert status_resp.headers["cache-control"] == "no-store"

        assert client.get("/api/v1/intraday/board").status_code == 503
        assert client.get("/api/v1/intraday/quotes?symbols=VCB").status_code == 503
        assert client.get("/api/v1/intraday/bars/VCB").status_code == 503
        assert client.post("/api/v1/intraday/refresh").status_code == 503


def test_intraday_endpoints_filtering_sorting_bars_and_refresh_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTRADAY_BETA_ENABLED", "false")
    monkeypatch.setenv("VNOPT_RATE_LIMIT_ENABLED", "false")

    fake_provider = _FakeBoardProvider(_sample_quotes(), _sample_indices())
    mono_time = [100.0]
    fixed_ict = datetime(2026, 11, 25, 10, 15, 0, tzinfo=VIETNAM_UTC_OFFSET)

    poller = IntradayPoller(
        settings=IntradaySettings(
            enabled=True,
            poll_interval_seconds=5.0,
            refresh_cooldown_seconds=3.0,
        ),
        symbol_set_loader=_sample_universe,
        provider=FailoverIntradayProvider([fake_provider]),
        clock=lambda: fixed_ict,
        monotonic=lambda: mono_time[0],
    )

    app = create_app()
    app.state.intraday_poller = poller

    with TestClient(app) as client:
        # 1. Board triggers lazy bootstrap fetch & returns default sort (total_value desc)
        board_resp = client.get("/api/v1/intraday/board")
        assert board_resp.status_code == 200
        board = board_resp.json()
        assert board["session_phase"] == "CONTINUOUS_AM"
        assert board["provider_used"] == "vps"
        assert board["is_provisional"] is True
        assert board["total_count"] == 3
        assert board["filtered_count"] == 3
        assert [item["symbol"] for item in board["items"]] == ["FPT", "VCB", "PVS"]
        by_sym = {item["symbol"]: item for item in board["items"]}
        assert by_sym["FPT"]["market_cap"] == 200_000_000_000_000.0
        assert by_sym["FPT"]["is_vn30"] is True
        assert by_sym["VCB"]["market_cap"] == 500_000_000_000_000.0
        assert by_sym["VCB"]["is_vn30"] is True
        assert by_sym["PVS"]["market_cap"] == 15_000_000_000_000.0
        assert by_sym["PVS"]["is_vn30"] is False
        assert board["blocks"]["breadth"]["advancers"] == 2
        assert board["blocks"]["breadth"]["decliners"] == 1
        assert board["blocks"]["liquidity"]["total_volume"] == 3_500_000
        by_exchange = board["blocks"]["by_exchange"]
        assert set(by_exchange.keys()) == {"HOSE", "HNX", "UPCOM"}
        assert by_exchange["HOSE"]["breadth"]["total_tickers"] == 2
        assert by_exchange["HOSE"]["breadth"]["advancers"] == 1
        assert by_exchange["HOSE"]["breadth"]["decliners"] == 1
        assert by_exchange["HOSE"]["liquidity"]["total_volume"] == 3_000_000
        assert by_exchange["HOSE"]["liquidity"]["total_value"] == 227_000_000_000.0
        assert by_exchange["HOSE"]["foreign_flow"]["net_volume"] == 100_000
        assert by_exchange["HNX"]["breadth"]["total_tickers"] == 1
        assert by_exchange["HNX"]["breadth"]["advancers"] == 1
        assert by_exchange["HNX"]["liquidity"]["total_volume"] == 500_000
        assert by_exchange["UPCOM"]["breadth"]["total_tickers"] == 0
        assert [idx["code"] for idx in board["indices"]] == [
            "VNINDEX",
            "VN30",
            "HNXINDEX",
            "UPCOMINDEX",
        ]
        assert board["indices"][0]["name"] == "VN-Index"
        assert board["indices"][0]["value"] == 1662.02
        assert fake_provider.call_count == 1
        assert fake_provider.index_call_count == 1

        # 2. Board filtering & sorting
        filtered = client.get(
            "/api/v1/intraday/board",
            params={"exchange": "HOSE", "sort_by": "change_pct", "sort_dir": "desc"},
        ).json()
        assert [item["symbol"] for item in filtered["items"]] == ["VCB", "FPT"]

        by_sector = client.get("/api/v1/intraday/board", params={"sector": "Oil & Gas"}).json()
        assert [item["symbol"] for item in by_sector["items"]] == ["PVS"]

        by_search = client.get("/api/v1/intraday/board", params={"search": "bank"}).json()
        assert [item["symbol"] for item in by_search["items"]] == ["VCB"]

        # 3. Status reflects populated snapshot
        status = client.get("/api/v1/intraday/status").json()
        assert status["enabled"] is True
        assert status["ticker_count"] == 3
        assert status["provider_used"] == "vps"
        assert status["session_phase"] == "CONTINUOUS_AM"

        # 4. Lightweight subset quotes
        quotes_resp = client.get("/api/v1/intraday/quotes", params={"symbols": "VCB,PVS,UNKNOWN"})
        assert quotes_resp.status_code == 200
        quotes_body = quotes_resp.json()
        assert set(quotes_body["quotes"].keys()) == {"VCB", "PVS"}
        assert quotes_body["missing"] == ["UNKNOWN"]

        # 5. 1-minute bars for VCB
        bars_resp = client.get("/api/v1/intraday/bars/VCB")
        assert bars_resp.status_code == 200
        bars_body = bars_resp.json()
        assert bars_body["symbol"] == "VCB"
        assert len(bars_body["bars"]) == 1
        assert bars_body["bars"][0]["close"] == 49500.0
        assert bars_body["bars"][0]["is_provisional"] is True

        # 6. Manual refresh enforces 3s cooldown
        r1 = client.post("/api/v1/intraday/refresh").json()
        assert r1["refreshed"] is True
        assert r1["cooldown_remaining_seconds"] == 0.0
        assert fake_provider.call_count == 2

        # Immediate second refresh within 3s cooldown is throttled
        mono_time[0] = 101.0
        r2 = client.post("/api/v1/intraday/refresh").json()
        assert r2["refreshed"] is False
        assert r2["cooldown_remaining_seconds"] == pytest.approx(2.0)
        assert fake_provider.call_count == 2

        # After 3s cooldown elapses, refresh succeeds again even if index fetch degrades
        fake_provider.fail_indices = True
        mono_time[0] = 104.0
        r3 = client.post("/api/v1/intraday/refresh").json()
        assert r3["refreshed"] is True
        assert fake_provider.call_count == 3

        degraded_board = client.get("/api/v1/intraday/board").json()
        assert degraded_board["total_count"] == 3
        assert [idx["code"] for idx in degraded_board["indices"]] == [
            "VNINDEX",
            "VN30",
            "HNXINDEX",
            "UPCOMINDEX",
        ]


def test_intraday_board_search_uses_word_prefix_and_prioritizes_exact_symbol(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTRADAY_BETA_ENABLED", "false")
    monkeypatch.setenv("VNOPT_RATE_LIMIT_ENABLED", "false")

    quotes = [
        RawIntradayQuote(
            symbol="VIC",
            ref_price=40000,
            ceiling_price=42800,
            floor_price=37200,
            last_price=41000,
            total_volume=100_000,
            total_value=4_100_000_000,
        ),
        RawIntradayQuote(
            symbol="VICI",
            ref_price=20000,
            ceiling_price=21400,
            floor_price=18600,
            last_price=20500,
            total_volume=500_000,
            total_value=10_250_000_000,
        ),
        RawIntradayQuote(
            symbol="SSI",
            ref_price=30000,
            ceiling_price=32100,
            floor_price=27900,
            last_price=30500,
            total_volume=2_000_000,
            total_value=61_000_000_000,
        ),
        RawIntradayQuote(
            symbol="GEX",
            ref_price=22000,
            ceiling_price=23500,
            floor_price=20500,
            last_price=22500,
            total_volume=1_500_000,
            total_value=33_750_000_000,
        ),
        RawIntradayQuote(
            symbol="PVS",
            ref_price=35000,
            ceiling_price=38500,
            floor_price=31500,
            last_price=36000,
            total_volume=1_000_000,
            total_value=36_000_000_000,
        ),
        RawIntradayQuote(
            symbol="FPT",
            ref_price=130000,
            ceiling_price=139100,
            floor_price=120900,
            last_price=132000,
            total_volume=1_000_000,
            total_value=132_000_000_000,
        ),
    ]
    universe = UniverseSymbolSet.from_metas(
        [
            SymbolMeta(
                symbol="VIC",
                exchange="HOSE",
                sector="Real Estate",
                company_name="Vingroup Joint Stock Company",
            ),
            SymbolMeta(
                symbol="VICI",
                exchange="HOSE",
                sector="Real Estate",
                company_name="Example Holdings",
            ),
            SymbolMeta(
                symbol="SSI",
                exchange="HOSE",
                sector="Financial Services",
                company_name="SSI Securities Corporation",
            ),
            SymbolMeta(
                symbol="GEX",
                exchange="HOSE",
                sector="Industrial Goods & Services",
                company_name="Gelex Group Joint Stock Company",
            ),
            SymbolMeta(
                symbol="PVS",
                exchange="HNX",
                sector="Oil & Gas",
                company_name="PetroVietnam Technical Services",
            ),
            SymbolMeta(
                symbol="FPT",
                exchange="HOSE",
                sector="Technology",
                company_name="FPT Corporation",
            ),
        ]
    )

    fixed_ict = datetime(2026, 11, 25, 10, 15, 0, tzinfo=VIETNAM_UTC_OFFSET)
    poller = IntradayPoller(
        settings=IntradaySettings(enabled=True, poll_interval_seconds=5.0),
        symbol_set_loader=lambda: universe,
        provider=FailoverIntradayProvider([_FakeBoardProvider(quotes)]),
        clock=lambda: fixed_ict,
    )

    app = create_app()
    app.state.intraday_poller = poller

    with TestClient(app) as client:
        # "VIC" does not match "Services" in sector or company_name; exact match ranks first
        vic_res = client.get("/api/v1/intraday/board", params={"search": "VIC"}).json()
        assert [item["symbol"] for item in vic_res["items"]] == ["VIC", "VICI"]

        # "tech" matches Technology sector and Technical company_name prefix
        tech_res = client.get("/api/v1/intraday/board", params={"search": "tech"}).json()
        assert [item["symbol"] for item in tech_res["items"]] == ["FPT", "PVS"]

        # "vingroup" matches VIC via company_name
        vin_res = client.get("/api/v1/intraday/board", params={"search": "vingroup"}).json()
        assert [item["symbol"] for item in vin_res["items"]] == ["VIC"]

        # Multi-token prefix match works across words in sector
        real_res = client.get("/api/v1/intraday/board", params={"search": "real est"}).json()
        assert [item["symbol"] for item in real_res["items"]] == ["VICI", "VIC"]


def test_intraday_board_and_quotes_serialize_order_book_levels() -> None:
    bids = ((49450.0, 12000), (49400.0, 8500), (49350.0, 20000))
    asks = ((49500.0, 15000), (49550.0, 6000), (49600.0, 11000))
    quotes = [
        RawIntradayQuote(
            symbol="VCB",
            ref_price=48650,
            ceiling_price=52000,
            floor_price=45250,
            last_price=49500,
            total_volume=2_000_000,
            total_value=99_000_000_000,
            bid_levels=bids,
            ask_levels=asks,
        ),
        RawIntradayQuote(
            symbol="FPT",
            ref_price=130000,
            ceiling_price=139100,
            floor_price=120900,
            last_price=130500,
            total_volume=500_000,
            total_value=65_250_000_000,
        ),
    ]
    universe = UniverseSymbolSet.from_metas(
        [
            SymbolMeta(symbol="VCB", exchange="HOSE", sector="Banks"),
            SymbolMeta(symbol="FPT", exchange="HOSE", sector="Technology"),
        ]
    )
    fixed_ict = datetime(2026, 11, 25, 10, 15, 0, tzinfo=VIETNAM_UTC_OFFSET)
    poller = IntradayPoller(
        settings=IntradaySettings(enabled=True, poll_interval_seconds=5.0),
        symbol_set_loader=lambda: universe,
        provider=FailoverIntradayProvider([_FakeBoardProvider(quotes)]),
        clock=lambda: fixed_ict,
    )
    app = create_app()
    app.state.intraday_poller = poller

    expected_bids = [[49450.0, 12000], [49400.0, 8500], [49350.0, 20000]]
    expected_asks = [[49500.0, 15000], [49550.0, 6000], [49600.0, 11000]]

    with TestClient(app) as client:
        board = client.get("/api/v1/intraday/board").json()
        by_symbol = {item["symbol"]: item for item in board["items"]}
        assert by_symbol["VCB"]["bid_levels"] == expected_bids
        assert by_symbol["VCB"]["ask_levels"] == expected_asks
        assert by_symbol["FPT"]["bid_levels"] == []
        assert by_symbol["FPT"]["ask_levels"] == []

        subset = client.get("/api/v1/intraday/quotes", params={"symbols": "VCB,FPT"}).json()
        assert subset["quotes"]["VCB"]["bid_levels"] == expected_bids
        assert subset["quotes"]["VCB"]["ask_levels"] == expected_asks
        assert subset["quotes"]["FPT"]["bid_levels"] == []
        assert subset["quotes"]["FPT"]["ask_levels"] == []
