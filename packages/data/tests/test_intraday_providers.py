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
    parse_ssi_payload,
    parse_vci_payload,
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
