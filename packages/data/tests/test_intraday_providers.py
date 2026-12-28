"""Unit tests for isolated intraday batch providers (static fixtures, no network)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from data.v2.intraday.config import IntradaySettings
from data.v2.intraday.providers import (
    FailoverIntradayProvider,
    IntradayProviderError,
    SsiBoardProvider,
    VciBoardProvider,
    VpsBoardProvider,
    parse_ssi_index_payload,
    parse_ssi_payload,
    parse_vci_index_payload,
    parse_vci_payload,
    parse_vps_index_payload,
    parse_vps_payload,
)
from data.v2.intraday.stream_pure import compute_effective_price

# Static fixtures modeled directly after verified live responses.
VPS_FIXTURE: list[dict[str, Any]] = [
    {
        "sym": "VCB",
        "c": 52.0,
        "f": 45.25,
        "r": 48.65,
        "lastPrice": 48.0,
        "lastVolume": 20,
        "lot": 275140,
        "avePrice": "48.18",
        "highPrice": "48.55",
        "lowPrice": "48.0",
        "fBVol": "45202",
        "fSVolume": "96260",
        "g1": "47.95|1530|d",
        "g2": "47.9|5290|d",
        "g3": "47.85|2130|d",
        "g4": "48.0|23800|d",
        "g5": "48.05|3060|d",
        "g6": "48.1|3550|d",
        "mp": None,
    },
    {
        # ATO illiquid ticker: lastPrice == 0, expected mp == 49.0, fallback fSVol key
        "sym": "FPT",
        "c": 51.6,
        "f": 44.95,
        "r": 48.3,
        "lastPrice": 0,
        "lastVolume": 0,
        "lot": 0,
        "avePrice": "0",
        "highPrice": "0",
        "lowPrice": "0",
        "fBVol": "100",
        "fSVol": "50",
        "mp": 49.0,
    },
    # Malformed rows should be skipped gracefully
    {"sym": "", "lastPrice": 10},
    {"lastPrice": 10},
]

SSI_FIXTURE: dict[str, Any] = {
    "code": "SUCCESS",
    "data": [
        {
            "stockSymbol": "VCB",
            "refPrice": 48650,
            "ceiling": 52000,
            "floor": 45250,
            "matchedPrice": 48000,
            "expectedMatchedPrice": 48000,
            "matchedVolume": 200,
            "nmTotalTradedQty": 2751400,
            "nmTotalTradedValue": 132553090000,
            "highest": 48550,
            "lowest": 48000,
            "avgPrice": 48176.6,
            "buyForeignQtty": 452020,
            "sellForeignQtty": 962600,
            "best1Bid": 47950,
            "best1BidVol": 15300,
            "best1Offer": 48000,
            "best1OfferVol": 238000,
        },
        {
            # ATO zero matchedPrice with expectedMatchedPrice populated
            "stockSymbol": "HPG",
            "refPrice": 28000,
            "ceiling": 29950,
            "floor": 26050,
            "matchedPrice": 0,
            "expectedMatchedPrice": 28500,
            "matchedVolume": 0,
            "nmTotalTradedQty": 0,
            "nmTotalTradedValue": 0,
            "highest": 0,
            "lowest": 0,
            "avgPrice": 0,
            "buyForeignQtty": 0,
            "sellForeignQtty": 0,
        },
        {
            # Ticker outside universe should be filtered out
            "stockSymbol": "OUTSIDE",
            "refPrice": 10000,
            "matchedPrice": 10100,
        },
    ],
}

VCI_FIXTURE: list[dict[str, Any]] = [
    {
        "listingInfo": {
            "symbol": "VCB",
            "refPrice": 48650,
            "ceiling": 52000,
            "floor": 45250,
        },
        "matchPrice": {
            "symbol": "VCB",
            "matchPrice": 48000,
            "matchVol": 200,
            "accumulatedVolume": 2751400,
            "accumulatedValue": 132553.09,  # millions of VND -> 132,553,090,000 VND
            "highest": 48550,
            "lowest": 48000,
            "avgMatchPrice": 48176.6,
            "foreignBuyVolume": 452020,
            "foreignSellVolume": 962600,
            "matchPriceATO": 48100,
            "matchPriceATC": 48000,
        },
        "bidAsk": {
            "bidPrices": [{"price": 47950, "volume": 15300}],
            "askPrices": [{"price": 48000, "volume": 238000}],
        },
    },
    # Malformed entry without symbol
    {"listingInfo": {}, "matchPrice": {}},
]


def test_parse_vps_unit_normalization_and_orderbook() -> None:
    quotes = parse_vps_payload(VPS_FIXTURE)
    assert len(quotes) == 2

    vcb = quotes[0]
    assert vcb.symbol == "VCB"
    assert vcb.ref_price == 48650.0
    assert vcb.ceiling_price == 52000.0
    assert vcb.floor_price == 45250.0
    assert vcb.last_price == 48000.0
    assert vcb.matched_volume == 200
    assert vcb.total_volume == 2_751_400
    assert vcb.avg_price == 48180.0
    assert vcb.total_value == pytest.approx(48180.0 * 2_751_400)
    assert vcb.foreign_buy_vol == 452_020
    assert vcb.foreign_sell_vol == 962_600
    assert vcb.bid_levels[0] == (47950.0, 15300)
    assert vcb.ask_levels[0] == (48000.0, 238000)

    fpt = quotes[1]
    assert fpt.symbol == "FPT"
    assert fpt.last_price == 0.0
    assert fpt.expected_price == 49000.0
    assert fpt.foreign_buy_vol == 1000
    assert fpt.foreign_sell_vol == 500
    # ATO guardrail uses expected_price instead of 0
    assert compute_effective_price(fpt.last_price, fpt.expected_price, fpt.ref_price) == 49000.0


def test_parse_ssi_unit_normalization_and_filtering() -> None:
    quotes = parse_ssi_payload(SSI_FIXTURE, allowed_symbols=frozenset({"VCB", "HPG"}))
    assert [q.symbol for q in quotes] == ["VCB", "HPG"]

    vcb, hpg = quotes
    assert vcb.ref_price == 48650.0
    assert vcb.last_price == 48000.0
    assert vcb.matched_volume == 200
    assert vcb.total_volume == 2_751_400
    assert vcb.total_value == 132_553_090_000.0
    assert vcb.foreign_buy_vol == 452_020
    assert vcb.foreign_sell_vol == 962_600

    # HPG ATO fallback: matchedPrice=0 -> expectedMatchedPrice=28500
    assert hpg.last_price == 0.0
    assert hpg.expected_price == 28500.0
    assert compute_effective_price(hpg.last_price, hpg.expected_price, hpg.ref_price) == 28500.0
    # When both matchedPrice and expectedMatchedPrice are 0, fall back to ref_price
    assert compute_effective_price(0.0, 0.0, hpg.ref_price) == 28000.0


def test_parse_vci_unit_normalization() -> None:
    quotes = parse_vci_payload(VCI_FIXTURE)
    assert len(quotes) == 1
    vcb = quotes[0]
    assert vcb.symbol == "VCB"
    assert vcb.ref_price == 48650.0
    assert vcb.last_price == 48000.0
    assert vcb.total_volume == 2_751_400
    assert vcb.total_value == pytest.approx(132_553_090_000.0)
    assert vcb.foreign_buy_vol == 452_020
    assert vcb.foreign_sell_vol == 962_600
    assert vcb.bid_levels == ((47950.0, 15300),)
    assert vcb.ask_levels == ((48000.0, 238000),)


def test_parsers_reject_non_list_payloads() -> None:
    with pytest.raises(IntradayProviderError):
        parse_vps_payload({"unexpected": "dict"})
    with pytest.raises(IntradayProviderError):
        parse_ssi_payload({"data": "not-a-list"})
    with pytest.raises(IntradayProviderError):
        parse_vci_payload("not-a-list")


def test_failover_vps_to_ssi_to_vci_and_backoff() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if "vps.com.vn" in url:
            return httpx.Response(429, text="rate limited")
        if "ssi.com.vn" in url:
            return httpx.Response(503, text="service unavailable")
        if "vietcap.com.vn" in url:
            return httpx.Response(200, json=VCI_FIXTURE)
        return httpx.Response(404)

    settings = IntradaySettings(
        retry_attempts=1,
        retry_backoff_seconds=0.0,
        request_timeout_seconds=2.0,
    )

    async def _run() -> tuple[str, list[Any]]:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            chain = FailoverIntradayProvider(
                [
                    VpsBoardProvider(settings, client=client),
                    SsiBoardProvider(settings, client=client),
                    VciBoardProvider(settings, client=client),
                ]
            )
            return await chain.fetch_batch(["VCB"], exchanges=frozenset({"HOSE"}))

    provider_id, quotes = asyncio.run(_run())
    assert provider_id == "vci"
    assert len(quotes) == 1
    assert quotes[0].symbol == "VCB"
    # VPS tried twice (initial + 1 retry), SSI tried twice, VCI succeeded once.
    assert sum("vps.com.vn" in u for u in calls) == 2
    assert sum("ssi.com.vn" in u for u in calls) == 2
    assert sum("vietcap.com.vn" in u for u in calls) == 1


def test_failover_raises_when_all_providers_fail() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    settings = IntradaySettings(retry_attempts=0, retry_backoff_seconds=0.0)

    async def _run() -> None:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            chain = FailoverIntradayProvider.default(settings, client=client)
            await chain.fetch_batch(["VCB"], exchanges=frozenset({"HOSE"}))

    with pytest.raises(IntradayProviderError, match="All intraday providers failed"):
        asyncio.run(_run())


VPS_INDEX_FIXTURE: list[dict[str, Any]] = [
    {
        "mc": "10",
        "cIndex": 1662.02,
        "oIndex": 1660.10,
        "vol": 559_534_683,
        "value": 12_743_245.033,  # millions of VND -> 12,743,245,033,000 VND
        "ot": "1.92|0.12%|12743245.033|155|161|65",
    },
    {
        "mc": "11",
        "cIndex": 1765.40,
        "oIndex": 1755.96,
        "vol": 232_533_310,
        "value": 6_958_251.388,
        "ot": "9.44|0.54%|6958251.388|16|8|6",
    },
    {
        "mc": "02",
        "cIndex": 228.32,
        "oIndex": 226.83,
        "vol": 48_868_475,
        "value": 623_383.212,
        "ot": "1.49|0.66%|623383.212|48|61|66",
    },
    {
        "mc": "03",
        "cIndex": 119.48,
        "oIndex": 119.24,
        "vol": 26_110_373,
        "value": 456_039.984,
        "ot": "0.24|0.20%|456039.984|98|89|75",
    },
    # Unknown market code should be ignored
    {"mc": "99", "cIndex": 100.0, "oIndex": 100.0},
]

SSI_INDEX_FIXTURE: dict[str, Any] = {
    "code": "SUCCESS",
    "data": [
        {
            "indexId": "VNINDEX",
            "indexValue": 1662.02,
            "prevIndexValue": 1660.10,
            "change": 1.92,
            "changePercent": 0.12,
            "chartHigh": 1679.17,
            "chartLow": 1646.60,
            "allQty": 559_534_683,
            "allValue": 12_743_245_033_370,  # native VND
            "advances": 155,
            "declines": 161,
            "nochanges": 65,
        },
        {
            # Discontinued HNXINDEX should be ignored in live intraday feeds
            "indexId": "HNXIndex",
            "indexValue": 228.32,
            "prevIndexValue": 226.83,
            "change": 1.49,
            "changePercent": 0.66,
            "allQty": 48_868_475,
            "allValue": 623_383_212_000,
            "advances": 48,
            "declines": 61,
            "nochanges": 66,
        },
        {
            "indexId": "HNXUpcomIndex",
            "indexValue": 119.48,
            "prevIndexValue": 119.24,
            "change": 0.24,
            "changePercent": 0.20,
            "chartHigh": 119.74,
            "chartLow": 119.26,
            "allQty": 26_110_373,
            "allValue": 456_039_984_200,
            "advances": 98,
            "declines": 89,
            "nochanges": 75,
        },
    ],
}

VCI_INDEX_FIXTURE: list[dict[str, Any]] = [
    {
        "symbol": "VNINDEX",
        "price": 1662.02,
        "refPrice": 1660.10,
        "change": 1.92,
        "changePercent": 0.1157,
        "totalShares": 559_534_683,
        "totalValue": 12_743_245.03337,  # millions of VND -> 12,743,245,033,370 VND
        "totalStockIncrease": 155,
        "totalStockDecline": 161,
        "totalStockNoChange": 65,
    },
    {
        # Discontinued HNXINDEX should be ignored in live intraday feeds
        "symbol": "HNXIndex",
        "price": 228.32,
        "refPrice": 226.83,
        "change": 1.49,
        "changePercent": 0.6569,
        "totalShares": 48_868_475,
        "totalValue": 623_383.2119,
        "totalStockIncrease": 48,
        "totalStockDecline": 61,
        "totalStockNoChange": 66,
    },
    {
        "symbol": "HNXUpcomIndex",
        "price": 119.48,
        "refPrice": 119.24,
        "change": 0.24,
        "changePercent": 0.2013,
        "totalShares": 26_110_373,
        "totalValue": 456_039.9842,
        "totalStockIncrease": 98,
        "totalStockDecline": 89,
        "totalStockNoChange": 75,
    },
]


def test_parse_index_payloads_unit_normalization() -> None:
    vps_indices = parse_vps_index_payload(VPS_INDEX_FIXTURE)
    assert [idx.code for idx in vps_indices] == ["VNINDEX", "VN30", "UPCOMINDEX"]
    vni_vps = vps_indices[0]
    assert vni_vps.value == 1662.02
    assert vni_vps.ref_value == 1660.10
    assert vni_vps.change == 1.92
    assert vni_vps.change_pct == 0.12
    assert vni_vps.total_volume == 559_534_683
    assert vni_vps.total_value == pytest.approx(12_743_245_033_000.0)
    assert (vni_vps.advancers, vni_vps.decliners, vni_vps.unchanged) == (155, 161, 65)

    ssi_indices = parse_ssi_index_payload(SSI_INDEX_FIXTURE)
    assert [idx.code for idx in ssi_indices] == ["VNINDEX", "UPCOMINDEX"]
    vni_ssi = ssi_indices[0]
    assert vni_ssi.high == 1679.17
    assert vni_ssi.low == 1646.60
    assert vni_ssi.total_volume == 559_534_683
    assert vni_ssi.total_value == 12_743_245_033_370.0
    assert (vni_ssi.advancers, vni_ssi.decliners, vni_ssi.unchanged) == (155, 161, 65)

    vci_indices = parse_vci_index_payload(VCI_INDEX_FIXTURE)
    assert [idx.code for idx in vci_indices] == ["VNINDEX", "UPCOMINDEX"]
    vni_vci = vci_indices[0]
    assert vni_vci.value == 1662.02
    assert vni_vci.change_pct == 0.12
    assert vni_vci.total_volume == 559_534_683
    assert vni_vci.total_value == pytest.approx(12_743_245_033_370.0)
    assert (vni_vci.advancers, vni_vci.decliners, vni_vci.unchanged) == (155, 161, 65)


def test_index_failover_vps_to_ssi_to_vci() -> None:
    calls: list[str] = []
    bodies: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if "vps.com.vn" in url:
            return httpx.Response(503, text="vps down")
        if "ssi.com.vn" in url:
            bodies["ssi"] = request.content
            return httpx.Response(500, text="ssi down")
        if "vietcap.com.vn" in url:
            bodies["vci"] = request.content
            return httpx.Response(200, json=VCI_INDEX_FIXTURE)
        return httpx.Response(404)

    settings = IntradaySettings(retry_attempts=0, retry_backoff_seconds=0.0)

    async def _run() -> tuple[str, list[Any]]:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            chain = FailoverIntradayProvider.default(settings, client=client)
            return await chain.fetch_indices()

    provider_id, indices = asyncio.run(_run())
    assert provider_id == "vci"
    assert [idx.code for idx in indices] == ["VNINDEX", "UPCOMINDEX"]
    assert len(calls) == 3
    assert calls[0].endswith("/10,11,03")
    assert b"HNXIndex" not in bodies["ssi"]
    assert b"HNXIndex" not in bodies["vci"]


def test_parse_vps_index_payload_reconciles_sign() -> None:
    payload: list[dict[str, Any]] = [
        {
            # Down day with unsigned ot magnitudes (VNINDEX)
            "mc": "10",
            "cIndex": 1605.59,
            "oIndex": 1619.59,
            "vol": 400_000_000,
            "value": 10_850_000.0,
            "ot": "14.00|0.86%|10850000.0|100|250|50",
        },
        {
            # Down day with unsigned ot magnitudes (VN30)
            "mc": "11",
            "cIndex": 1700.28,
            "oIndex": 1712.07,
            "vol": 200_000_000,
            "value": 6_020_000.0,
            "ot": "11.79|0.69%|6020000.0|5|22|3",
        },
        {
            # Discontinued HNXINDEX (mc="02") is ignored
            "mc": "02",
            "cIndex": 225.00,
            "oIndex": 226.50,
            "vol": 30_000_000,
            "value": 500_000.0,
            "ot": "-1.50|-0.66%|500000.0|40|80|50",
        },
        {
            # Flat day (cIndex == oIndex)
            "mc": "03",
            "cIndex": 119.24,
            "oIndex": 119.24,
            "vol": 10_000_000,
            "value": 200_000.0,
            "ot": "0.50|0.42%|200000.0|50|50|100",
        },
    ]
    indices = {idx.code: idx for idx in parse_vps_index_payload(payload)}
    assert "HNXINDEX" not in indices
    assert indices["VNINDEX"].change == -14.0
    assert indices["VNINDEX"].change_pct == -0.86
    assert (
        indices["VNINDEX"].advancers,
        indices["VNINDEX"].decliners,
        indices["VNINDEX"].unchanged,
    ) == (100, 250, 50)
    assert indices["VN30"].change == -11.79
    assert indices["VN30"].change_pct == -0.69
    assert indices["UPCOMINDEX"].change == 0.0
    assert indices["UPCOMINDEX"].change_pct == 0.0

    # Down day where ot already carries a '-' prefix must not double-negate
    signed_down_payload: list[dict[str, Any]] = [
        {
            "mc": "03",
            "cIndex": 118.00,
            "oIndex": 119.50,
            "vol": 30_000_000,
            "value": 500_000.0,
            "ot": "-1.50|-1.26%|500000.0|40|80|50",
        }
    ]
    signed_down = parse_vps_index_payload(signed_down_payload)
    assert signed_down[0].change == -1.5
    assert signed_down[0].change_pct == -1.26

    # Up day (cIndex > oIndex) stays positive
    up_payload: list[dict[str, Any]] = [
        {
            "mc": "10",
            "cIndex": 1662.02,
            "oIndex": 1660.10,
            "vol": 500_000_000,
            "value": 12_000_000.0,
            "ot": "1.92|0.12%|12000000.0|155|161|65",
        }
    ]
    up_indices = parse_vps_index_payload(up_payload)
    assert up_indices[0].change == 1.92
    assert up_indices[0].change_pct == 0.12

    # Down day where ot gave 0 falls back to value - ref_value
    zero_ot_payload: list[dict[str, Any]] = [
        {
            "mc": "10",
            "cIndex": 1605.59,
            "oIndex": 1619.59,
            "vol": 400_000_000,
            "value": 10_850_000.0,
            "ot": "0.00|0.00%|10850000.0|100|250|50",
        }
    ]
    zero_ot_indices = parse_vps_index_payload(zero_ot_payload)
    assert zero_ot_indices[0].change == -14.0
    assert zero_ot_indices[0].change_pct == -0.86


def test_ssi_board_provider_maps_legacy_hnx_to_hose_and_never_polls_hnx() -> None:
    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(200, json=SSI_FIXTURE)

    settings = IntradaySettings(retry_attempts=0, retry_backoff_seconds=0.0)

    async def _run() -> list[Any]:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            provider = SsiBoardProvider(settings, client=client)
            return await provider.fetch_batch(
                ["VCB"], exchanges=frozenset({"HNX", "UPCOM"})
            )

    asyncio.run(_run())
    assert any(url.endswith("/hose") for url in requested_urls)
    assert any(url.endswith("/upcom") for url in requested_urls)
    assert not any(url.endswith("/hnx") for url in requested_urls)
