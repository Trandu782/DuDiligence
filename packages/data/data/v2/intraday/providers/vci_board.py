"""Failover 2 intraday batch provider: VCI batch symbol list endpoint.

Endpoint:
    ``POST https://trading.vietcap.com.vn/api/price/symbols/getList``
    Body: ``{"symbols": ["VCB", "FPT", ...]}``

Verified unit conversions (against SSI iBoard live data):
- Prices (``listingInfo.refPrice/ceiling/floor``, ``matchPrice.matchPrice``,
  ``highest``, ``lowest``, ``avgMatchPrice``, ``matchPriceATO``, ``matchPriceATC``):
  **VND** (multiplier ``1``).
- Volumes (``matchPrice.matchVol``, ``accumulatedVolume``, ``foreignBuyVolume``,
  ``foreignSellVolume``): **shares** (multiplier ``1``).
- Traded value (``matchPrice.accumulatedValue``): **millions of VND**
  -> multiply by ``1_000_000`` to normalize to VND.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from data.v2.intraday.config import IntradaySettings
from data.v2.intraday.providers.base import (
    IntradayProviderError,
    chunk_symbols,
    request_json_with_backoff,
    safe_float,
    safe_int,
)
from data.v2.intraday.schemas import RawIntradayIndexQuote, RawIntradayQuote

_VCI_VALUE_MULTIPLIER = 1_000_000.0
_VCI_ORIGIN = "https://trading.vietcap.com.vn"
_VCI_REFERER = "https://trading.vietcap.com.vn/"
_VCI_INDEX_SYMBOLS: tuple[str, ...] = ("VNINDEX", "VN30", "HNXIndex", "HNXUpcomIndex")
_VCI_INDEX_CODE_MAP: dict[str, str] = {
    "VNINDEX": "VNINDEX",
    "VN30": "VN30",
    "HNXINDEX": "HNXINDEX",
    "HNXUPCOMINDEX": "UPCOMINDEX",
}


def _parse_vci_book_levels(entries: Any) -> tuple[tuple[float, int], ...]:
    if not isinstance(entries, list):
        return ()
    levels: list[tuple[float, int]] = []
    for entry in entries[:3]:
        if not isinstance(entry, Mapping):
            continue
        price = round(safe_float(entry.get("price")), 2)
        vol = safe_int(entry.get("volume"))
        if price > 0 and vol > 0:
            levels.append((price, vol))
    return tuple(levels)


def parse_vci_payload(payload: Any) -> list[RawIntradayQuote]:
    """Parse a VCI ``symbols/getList`` JSON response into :class:`RawIntradayQuote`s."""
    rows: Any = payload.get("data") if isinstance(payload, Mapping) else payload
    if not isinstance(rows, list):
        raise IntradayProviderError("VCI payload is not a JSON list.")

    quotes: list[RawIntradayQuote] = []
    for item in rows:
        if not isinstance(item, Mapping):
            continue
        listing = item.get("listingInfo")
        listing_map: Mapping[str, Any] = listing if isinstance(listing, Mapping) else {}
        match = item.get("matchPrice")
        match_map: Mapping[str, Any] = match if isinstance(match, Mapping) else {}
        bid_ask = item.get("bidAsk")
        bid_ask_map: Mapping[str, Any] = bid_ask if isinstance(bid_ask, Mapping) else {}

        raw_sym = listing_map.get("symbol") or match_map.get("symbol") or item.get("symbol")
        if not isinstance(raw_sym, str) or not raw_sym.strip():
            continue
        symbol = raw_sym.strip().upper()

        ref_price = round(
            safe_float(listing_map.get("refPrice") or match_map.get("referencePrice")),
            2,
        )
        ceiling_price = round(
            safe_float(listing_map.get("ceiling") or match_map.get("ceilingPrice")),
            2,
        )
        floor_price = round(
            safe_float(listing_map.get("floor") or match_map.get("floorPrice")),
            2,
        )
        last_price = round(safe_float(match_map.get("matchPrice")), 2)

        # During ATO/ATC auctions, VCI may populate matchPriceATC or matchPriceATO.
        expected_price = round(
            safe_float(match_map.get("matchPriceATC") or match_map.get("matchPriceATO")),
            2,
        )
        high_price = round(safe_float(match_map.get("highest")), 2)
        low_price = round(safe_float(match_map.get("lowest")), 2)
        avg_price = round(safe_float(match_map.get("avgMatchPrice")), 2)

        matched_volume = max(0, safe_int(match_map.get("matchVol")))
        total_volume = max(0, safe_int(match_map.get("accumulatedVolume")))
        accumulated_value_millions = safe_float(match_map.get("accumulatedValue"))
        total_value = max(0.0, round(accumulated_value_millions * _VCI_VALUE_MULTIPLIER, 2))

        foreign_buy_vol = max(0, safe_int(match_map.get("foreignBuyVolume")))
        foreign_sell_vol = max(0, safe_int(match_map.get("foreignSellVolume")))

        bid_levels = _parse_vci_book_levels(bid_ask_map.get("bidPrices"))
        ask_levels = _parse_vci_book_levels(bid_ask_map.get("askPrices"))

        quotes.append(
            RawIntradayQuote(
                symbol=symbol,
                ref_price=ref_price,
                ceiling_price=ceiling_price,
                floor_price=floor_price,
                last_price=last_price,
                expected_price=expected_price,
                matched_volume=matched_volume,
                total_volume=total_volume,
                total_value=total_value,
                high_price=high_price,
                low_price=low_price,
                avg_price=avg_price,
                foreign_buy_vol=foreign_buy_vol,
                foreign_sell_vol=foreign_sell_vol,
                bid_levels=bid_levels,
                ask_levels=ask_levels,
            )
        )
    return quotes


def parse_vci_index_payload(payload: Any) -> list[RawIntradayIndexQuote]:
    """Parse a VCI ``marketIndex/getList`` JSON response into :class:`RawIntradayIndexQuote`s.

    Verified unit conversions (cross-checked against SSI iBoard & VPS live data):
    - ``price`` / ``refPrice`` / ``change`` / ``changePercent``: index points / pct (x1).
    - ``totalShares``: native shares (x1).
    - ``totalValue``: millions of VND -> multiply by ``1_000_000`` to normalize to VND.
    """
    rows: Any = payload.get("data") if isinstance(payload, Mapping) else payload
    if not isinstance(rows, list):
        raise IntradayProviderError("VCI index payload is not a JSON list.")

    indices: list[RawIntradayIndexQuote] = []
    for item in rows:
        if not isinstance(item, Mapping):
            continue
        raw_sym = item.get("symbol")
        if not isinstance(raw_sym, str) or not raw_sym.strip():
            continue
        code = _VCI_INDEX_CODE_MAP.get(raw_sym.strip().upper())
        if code is None:
            continue

        value = round(safe_float(item.get("price")), 2)
        ref_value = round(safe_float(item.get("refPrice")), 2)
        change = round(safe_float(item.get("change")), 2)
        change_pct = round(safe_float(item.get("changePercent")), 2)
        high = round(safe_float(item.get("highest") or item.get("high")), 2)
        low = round(safe_float(item.get("lowest") or item.get("low")), 2)

        total_volume = max(0, safe_int(item.get("totalShares")))
        total_value = max(0.0, round(safe_float(item.get("totalValue")) * _VCI_VALUE_MULTIPLIER, 2))

        advancers = max(0, safe_int(item.get("totalStockIncrease")))
        decliners = max(0, safe_int(item.get("totalStockDecline")))
        unchanged = max(0, safe_int(item.get("totalStockNoChange")))

        indices.append(
            RawIntradayIndexQuote(
                code=code,
                value=value,
                ref_value=ref_value,
                change=change,
                change_pct=change_pct,
                high=high,
                low=low,
                total_volume=total_volume,
                total_value=total_value,
                advancers=advancers,
                decliners=decliners,
                unchanged=unchanged,
            )
        )
    return indices


class VciBoardProvider:
    """Failover 2 batch board provider backed by VCI ``symbols/getList``."""

    provider_id: str = "vci"

    def __init__(
        self,
        settings: IntradaySettings,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._client = client

    async def fetch_batch(
        self,
        symbols: Sequence[str],
        *,
        exchanges: frozenset[str] = frozenset({"HOSE"}),
    ) -> list[RawIntradayQuote]:
        """Fetch all ``symbols`` in 1-2 batched POST requests."""
        del exchanges
        chunks = chunk_symbols(symbols, self._settings.vci_batch_size)
        if not chunks:
            return []

        headers = {
            "User-Agent": self._settings.user_agent,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": _VCI_ORIGIN,
            "Referer": _VCI_REFERER,
        }

        async def _fetch_one(http: httpx.AsyncClient, batch: list[str]) -> list[RawIntradayQuote]:
            payload = await request_json_with_backoff(
                http,
                "POST",
                self._settings.vci_list_url,
                headers=headers,
                json_body={"symbols": batch},
                timeout_seconds=self._settings.request_timeout_seconds,
                retry_attempts=self._settings.retry_attempts,
                backoff_seconds=self._settings.retry_backoff_seconds,
            )
            return parse_vci_payload(payload)

        if self._client is not None:
            results = await asyncio.gather(*[_fetch_one(self._client, c) for c in chunks])
        else:
            async with httpx.AsyncClient() as http:
                results = await asyncio.gather(*[_fetch_one(http, c) for c in chunks])

        combined: list[RawIntradayQuote] = []
        for batch_quotes in results:
            combined.extend(batch_quotes)
        return combined

    async def fetch_indices(self) -> list[RawIntradayIndexQuote]:
        """Fetch live quotes for Vietnam's 4 canonical benchmark indices in one POST."""
        headers = {
            "User-Agent": self._settings.user_agent,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": _VCI_ORIGIN,
            "Referer": _VCI_REFERER,
        }
        body = {"symbols": list(_VCI_INDEX_SYMBOLS)}

        if self._client is not None:
            payload = await request_json_with_backoff(
                self._client,
                "POST",
                self._settings.vci_index_url,
                headers=headers,
                json_body=body,
                timeout_seconds=self._settings.request_timeout_seconds,
                retry_attempts=self._settings.retry_attempts,
                backoff_seconds=self._settings.retry_backoff_seconds,
            )
        else:
            async with httpx.AsyncClient() as http:
                payload = await request_json_with_backoff(
                    http,
                    "POST",
                    self._settings.vci_index_url,
                    headers=headers,
                    json_body=body,
                    timeout_seconds=self._settings.request_timeout_seconds,
                    retry_attempts=self._settings.retry_attempts,
                    backoff_seconds=self._settings.retry_backoff_seconds,
                )
        return parse_vci_index_payload(payload)


__all__ = ["VciBoardProvider", "parse_vci_index_payload", "parse_vci_payload"]
