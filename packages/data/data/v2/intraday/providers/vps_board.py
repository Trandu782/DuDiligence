"""Primary intraday batch provider: VPS public price board.

Endpoint:
    ``GET https://bgapidatafeed.vps.com.vn/getliststockdata/{SYM1,SYM2,...}``

Verified unit conversions (against SSI iBoard & VCI live data):
- Prices (``r``, ``c``, ``f``, ``lastPrice``, ``highPrice``, ``lowPrice``,
  ``avePrice``, ``mp``, and ``g1``..``g6`` prices) are reported in **thousands of VND**
  -> multiply by ``1_000`` to normalize to VND.
- Volumes (``lastVolume``, ``lot``, ``fBVol``, ``fSVolume``/``fSVol``, and
  ``g1``..``g6`` volumes) are reported in **10-share lots**
  -> multiply by ``10`` to normalize to shares.
- Total traded value is not emitted as a standalone field; computed as
  ``round(avg_price_vnd * total_volume_shares, 2)`` (falling back to
  ``effective_price * total_volume_shares`` in the reducer if ``avg_price == 0``).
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
from data.v2.intraday.schemas import RawIntradayQuote

_VPS_PRICE_MULTIPLIER = 1_000.0
_VPS_VOLUME_MULTIPLIER = 10


def _parse_vps_level(raw_level: Any) -> tuple[float, int] | None:
    """Parse one VPS order-book level string ``'price|vol|color'`` into ``(price_vnd, shares)``."""
    if not isinstance(raw_level, str) or "|" not in raw_level:
        return None
    parts = raw_level.split("|")
    if len(parts) < 2:
        return None
    price_k = safe_float(parts[0], default=0.0)
    vol_10s = safe_int(parts[1], default=0)
    if price_k <= 0 or vol_10s <= 0:
        return None
    return (round(price_k * _VPS_PRICE_MULTIPLIER, 2), vol_10s * _VPS_VOLUME_MULTIPLIER)


def parse_vps_payload(payload: Any) -> list[RawIntradayQuote]:
    """Parse a VPS ``getliststockdata`` JSON list into normalized :class:`RawIntradayQuote`s."""
    if not isinstance(payload, list):
        raise IntradayProviderError("VPS payload is not a JSON list.")

    quotes: list[RawIntradayQuote] = []
    for item in payload:
        if not isinstance(item, Mapping):
            continue
        raw_sym = item.get("sym")
        if not isinstance(raw_sym, str) or not raw_sym.strip():
            continue
        symbol = raw_sym.strip().upper()

        ref_price = round(safe_float(item.get("r")) * _VPS_PRICE_MULTIPLIER, 2)
        ceiling_price = round(safe_float(item.get("c")) * _VPS_PRICE_MULTIPLIER, 2)
        floor_price = round(safe_float(item.get("f")) * _VPS_PRICE_MULTIPLIER, 2)
        last_price = round(safe_float(item.get("lastPrice")) * _VPS_PRICE_MULTIPLIER, 2)
        expected_price = round(safe_float(item.get("mp")) * _VPS_PRICE_MULTIPLIER, 2)
        high_price = round(safe_float(item.get("highPrice")) * _VPS_PRICE_MULTIPLIER, 2)
        low_price = round(safe_float(item.get("lowPrice")) * _VPS_PRICE_MULTIPLIER, 2)
        avg_price = round(safe_float(item.get("avePrice")) * _VPS_PRICE_MULTIPLIER, 2)

        matched_volume = max(0, safe_int(item.get("lastVolume")) * _VPS_VOLUME_MULTIPLIER)
        total_volume = max(0, safe_int(item.get("lot")) * _VPS_VOLUME_MULTIPLIER)
        foreign_buy_vol = max(0, safe_int(item.get("fBVol")) * _VPS_VOLUME_MULTIPLIER)
        raw_f_sell = item.get("fSVolume")
        if raw_f_sell is None:
            raw_f_sell = item.get("fSVol")
        foreign_sell_vol = max(0, safe_int(raw_f_sell) * _VPS_VOLUME_MULTIPLIER)

        total_value = (
            round(avg_price * total_volume, 2)
            if avg_price > 0 and total_volume > 0
            else 0.0
        )

        # g1..g3 are top 3 bids; g4..g6 are top 3 asks.
        bid_levels = tuple(
            lvl
            for key in ("g1", "g2", "g3")
            if (lvl := _parse_vps_level(item.get(key))) is not None
        )
        ask_levels = tuple(
            lvl
            for key in ("g4", "g5", "g6")
            if (lvl := _parse_vps_level(item.get(key))) is not None
        )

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


class VpsBoardProvider:
    """Primary batch board provider backed by VPS public price board."""

    provider_id: str = "vps"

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
        """Fetch all ``symbols`` in 1-3 comma-separated GET requests."""
        del exchanges
        chunks = chunk_symbols(symbols, self._settings.vps_batch_size)
        if not chunks:
            return []

        headers = {"User-Agent": self._settings.user_agent, "Accept": "application/json"}
        base_url = self._settings.vps_base_url.rstrip("/")

        async def _fetch_one(http: httpx.AsyncClient, batch: list[str]) -> list[RawIntradayQuote]:
            url = f"{base_url}/{','.join(batch)}"
            payload = await request_json_with_backoff(
                http,
                "GET",
                url,
                headers=headers,
                timeout_seconds=self._settings.request_timeout_seconds,
                retry_attempts=self._settings.retry_attempts,
                backoff_seconds=self._settings.retry_backoff_seconds,
            )
            return parse_vps_payload(payload)

        if self._client is not None:
            results = await asyncio.gather(*[_fetch_one(self._client, c) for c in chunks])
        else:
            async with httpx.AsyncClient() as http:
                results = await asyncio.gather(*[_fetch_one(http, c) for c in chunks])

        combined: list[RawIntradayQuote] = []
        for batch_quotes in results:
            combined.extend(batch_quotes)
        return combined


__all__ = ["VpsBoardProvider", "parse_vps_payload"]
