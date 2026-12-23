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
from data.v2.intraday.schemas import RawIntradayIndexQuote, RawIntradayQuote

_VPS_PRICE_MULTIPLIER = 1_000.0
_VPS_VOLUME_MULTIPLIER = 10
_VPS_INDEX_VALUE_MULTIPLIER = 1_000_000.0
_VPS_INDEX_IDS: tuple[str, ...] = ("10", "11", "02", "03")
_VPS_INDEX_CODE_MAP: dict[str, str] = {
    "10": "VNINDEX",
    "11": "VN30",
    "02": "HNXINDEX",
    "03": "UPCOMINDEX",
}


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


def parse_vps_index_payload(payload: Any) -> list[RawIntradayIndexQuote]:
    """Parse a VPS ``getlistindexdetail`` JSON list into :class:`RawIntradayIndexQuote`s.

    Verified unit conversions (cross-checked against SSI iBoard & VCI live data):
    - ``cIndex`` / ``oIndex``: index points (multiplier ``1``).
    - ``vol``: native shares (multiplier ``1``).
    - ``value``: millions of VND -> multiply by ``1_000_000`` to normalize to VND.
    - ``ot``: pipe-delimited ``change|change_pct%|value|advancers|decliners|unchanged``.
      VPS emits **unsigned** (always positive) magnitudes for ``change`` and
      ``change_pct`` on down days, so their sign is reconciled against ``cIndex`` vs. ``oIndex``.
    """
    if not isinstance(payload, list):
        raise IntradayProviderError("VPS index payload is not a JSON list.")

    indices: list[RawIntradayIndexQuote] = []
    for item in payload:
        if not isinstance(item, Mapping):
            continue
        raw_mc = str(item.get("mc") or item.get("hashValue") or "").strip()
        code = _VPS_INDEX_CODE_MAP.get(raw_mc)
        if code is None:
            continue

        value = round(safe_float(item.get("cIndex")), 2)
        ref_value = round(safe_float(item.get("oIndex")), 2)
        high = round(safe_float(item.get("highIndex") or item.get("high")), 2)
        low = round(safe_float(item.get("lowIndex") or item.get("low")), 2)

        change = 0.0
        change_pct = 0.0
        advancers = 0
        decliners = 0
        unchanged = 0

        raw_ot = item.get("ot")
        if isinstance(raw_ot, str) and "|" in raw_ot:
            parts = raw_ot.split("|")
            if len(parts) >= 1:
                change = round(safe_float(parts[0]), 2)
            if len(parts) >= 2:
                change_pct = round(safe_float(parts[1].replace("%", "")), 2)
            if len(parts) >= 4:
                advancers = max(0, safe_int(parts[3]))
            if len(parts) >= 5:
                decliners = max(0, safe_int(parts[4]))
            if len(parts) >= 6:
                unchanged = max(0, safe_int(parts[5]))
        elif value > 0 and ref_value > 0:
            change = round(value - ref_value, 2)
            change_pct = round((change / ref_value) * 100.0, 2)

        if value > 0 and ref_value > 0:
            if value == ref_value:
                change = 0.0
                change_pct = 0.0
            else:
                delta = round(value - ref_value, 2)
                if change == 0.0:
                    change = delta
                if change_pct == 0.0:
                    change_pct = round((change / ref_value) * 100.0, 2)
                if value < ref_value:
                    change = -abs(change)
                    change_pct = -abs(change_pct)
                else:
                    change = abs(change)
                    change_pct = abs(change_pct)

        total_volume = max(0, safe_int(item.get("vol")))
        total_value = max(
            0.0,
            round(safe_float(item.get("value")) * _VPS_INDEX_VALUE_MULTIPLIER, 2),
        )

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

    async def fetch_indices(self) -> list[RawIntradayIndexQuote]:
        """Fetch live quotes for Vietnam's 4 canonical benchmark indices in one GET."""
        headers = {"User-Agent": self._settings.user_agent, "Accept": "application/json"}
        url = f"{self._settings.vps_index_url.rstrip('/')}/{','.join(_VPS_INDEX_IDS)}"

        if self._client is not None:
            payload = await request_json_with_backoff(
                self._client,
                "GET",
                url,
                headers=headers,
                timeout_seconds=self._settings.request_timeout_seconds,
                retry_attempts=self._settings.retry_attempts,
                backoff_seconds=self._settings.retry_backoff_seconds,
            )
        else:
            async with httpx.AsyncClient() as http:
                payload = await request_json_with_backoff(
                    http,
                    "GET",
                    url,
                    headers=headers,
                    timeout_seconds=self._settings.request_timeout_seconds,
                    retry_attempts=self._settings.retry_attempts,
                    backoff_seconds=self._settings.retry_backoff_seconds,
                )
        return parse_vps_index_payload(payload)


__all__ = ["VpsBoardProvider", "parse_vps_index_payload", "parse_vps_payload"]
