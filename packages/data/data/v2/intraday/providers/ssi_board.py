"""Failover 1 intraday batch provider: SSI iBoard exchange batch endpoint.

Endpoints:
    ``GET https://iboard-query.ssi.com.vn/stock/exchange/hose``
    ``GET https://iboard-query.ssi.com.vn/stock/exchange/upcom`` (when universe includes UPCoM)

HNX equities migrated to HOSE under Circular 139/2025/TT-BTC; any legacy
``HNX`` exchange key maps defensively to ``hose`` so ``/stock/exchange/hnx``
is never polled.

Verified unit conversions (already native VND and shares):
- Prices (``refPrice``, ``ceiling``, ``floor``, ``matchedPrice``,
  ``expectedMatchedPrice``, ``highest``, ``lowest``, ``avgPrice``, ``best1..3Bid/Offer``):
  **VND** (multiplier ``1``).
- Volumes (``matchedVolume``, ``nmTotalTradedQty`` / ``stockVol``,
  ``buyForeignQtty``, ``sellForeignQtty``, ``best1..3BidVol/OfferVol``):
  **shares** (multiplier ``1``).
- Traded value (``nmTotalTradedValue``): **VND** (multiplier ``1``).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from data.v2.intraday.config import IntradaySettings
from data.v2.intraday.providers.base import (
    IntradayProviderError,
    request_json_with_backoff,
    safe_float,
    safe_int,
)
from data.v2.intraday.schemas import RawIntradayIndexQuote, RawIntradayQuote

_EXCHANGE_TO_SSI_PATH: dict[str, str] = {
    "HOSE": "hose",
    "HSX": "hose",
    "HNX": "hose",
    "UPCOM": "upcom",
}
_SSI_INDEX_IDS: tuple[str, ...] = ("VNINDEX", "VN30", "HNXUpcomIndex")
_SSI_INDEX_CODE_MAP: dict[str, str] = {
    "VNINDEX": "VNINDEX",
    "VN30": "VN30",
    "HNXUPCOMINDEX": "UPCOMINDEX",
}


def parse_ssi_payload(
    payload: Any,
    *,
    allowed_symbols: frozenset[str] | None = None,
) -> list[RawIntradayQuote]:
    """Parse an SSI iBoard exchange batch payload and filter to ``allowed_symbols``."""
    rows: Any = payload.get("data") if isinstance(payload, Mapping) else payload
    if not isinstance(rows, list):
        raise IntradayProviderError("SSI iBoard payload does not contain a data list.")

    quotes: list[RawIntradayQuote] = []
    for item in rows:
        if not isinstance(item, Mapping):
            continue
        raw_sym = item.get("stockSymbol") or item.get("symbol")
        if not isinstance(raw_sym, str) or not raw_sym.strip():
            continue
        symbol = raw_sym.strip().upper()
        if allowed_symbols is not None and symbol not in allowed_symbols:
            continue

        ref_price = round(safe_float(item.get("refPrice")), 2)
        ceiling_price = round(safe_float(item.get("ceiling")), 2)
        floor_price = round(safe_float(item.get("floor")), 2)
        last_price = round(safe_float(item.get("matchedPrice")), 2)
        expected_price = round(safe_float(item.get("expectedMatchedPrice")), 2)
        high_price = round(safe_float(item.get("highest")), 2)
        low_price = round(safe_float(item.get("lowest")), 2)
        avg_price = round(safe_float(item.get("avgPrice")), 2)

        matched_volume = max(0, safe_int(item.get("matchedVolume")))
        raw_total_vol = item.get("nmTotalTradedQty")
        if raw_total_vol is None:
            raw_total_vol = item.get("stockVol")
        total_volume = max(0, safe_int(raw_total_vol))
        total_value = max(0.0, round(safe_float(item.get("nmTotalTradedValue")), 2))

        foreign_buy_vol = max(0, safe_int(item.get("buyForeignQtty")))
        foreign_sell_vol = max(0, safe_int(item.get("sellForeignQtty")))

        bid_levels = tuple(
            (round(p, 2), v)
            for idx in (1, 2, 3)
            if (p := safe_float(item.get(f"best{idx}Bid"))) > 0
            and (v := safe_int(item.get(f"best{idx}BidVol"))) > 0
        )
        ask_levels = tuple(
            (round(p, 2), v)
            for idx in (1, 2, 3)
            if (p := safe_float(item.get(f"best{idx}Offer"))) > 0
            and (v := safe_int(item.get(f"best{idx}OfferVol"))) > 0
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


def parse_ssi_index_payload(payload: Any) -> list[RawIntradayIndexQuote]:
    """Parse an SSI iBoard ``exchange-index/multiple`` JSON payload.

    Verified unit conversions (already native shares and VND):
    - ``indexValue`` / ``prevIndexValue`` / ``chartHigh`` / ``chartLow``: index points (x1).
    - ``allQty`` / ``totalQtty``: native shares (x1).
    - ``allValue`` / ``totalValue``: native VND (x1).
    """
    rows: Any = payload.get("data") if isinstance(payload, Mapping) else payload
    if not isinstance(rows, list):
        raise IntradayProviderError("SSI iBoard index payload does not contain a data list.")

    indices: list[RawIntradayIndexQuote] = []
    for item in rows:
        if not isinstance(item, Mapping):
            continue
        raw_id = item.get("indexId") or item.get("code")
        if not isinstance(raw_id, str) or not raw_id.strip():
            continue
        code = _SSI_INDEX_CODE_MAP.get(raw_id.strip().upper())
        if code is None:
            continue

        value = round(safe_float(item.get("indexValue")), 2)
        ref_value = round(safe_float(item.get("prevIndexValue")), 2)
        change = round(safe_float(item.get("change")), 2)
        change_pct = round(safe_float(item.get("changePercent")), 2)
        high = round(safe_float(item.get("chartHigh")), 2)
        low = round(safe_float(item.get("chartLow")), 2)

        raw_vol = item.get("allQty") if item.get("allQty") is not None else item.get("totalQtty")
        raw_val = (
            item.get("allValue") if item.get("allValue") is not None else item.get("totalValue")
        )
        total_volume = max(0, safe_int(raw_vol))
        total_value = max(0.0, round(safe_float(raw_val), 2))

        advancers = max(0, safe_int(item.get("advances")))
        decliners = max(0, safe_int(item.get("declines")))
        unchanged = max(0, safe_int(item.get("nochanges")))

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


class SsiBoardProvider:
    """Failover 1 batch board provider backed by SSI iBoard exchange endpoints."""

    provider_id: str = "ssi_iboard"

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
        """Fetch full exchange boards for the universe's exchanges and filter in memory."""
        allowed = frozenset(s.strip().upper() for s in symbols if s and s.strip())
        if not allowed:
            return []

        paths = sorted(
            {
                _EXCHANGE_TO_SSI_PATH[ex.strip().upper()]
                for ex in exchanges
                if ex.strip().upper() in _EXCHANGE_TO_SSI_PATH
            }
        )
        if not paths:
            paths = ["hose"]

        headers = {"User-Agent": self._settings.user_agent, "Accept": "application/json"}
        base_url = self._settings.ssi_base_url.rstrip("/")

        async def _fetch_exchange(http: httpx.AsyncClient, path: str) -> list[RawIntradayQuote]:
            url = f"{base_url}/{path}"
            payload = await request_json_with_backoff(
                http,
                "GET",
                url,
                headers=headers,
                timeout_seconds=self._settings.request_timeout_seconds,
                retry_attempts=self._settings.retry_attempts,
                backoff_seconds=self._settings.retry_backoff_seconds,
            )
            return parse_ssi_payload(payload, allowed_symbols=allowed)

        if self._client is not None:
            results = await asyncio.gather(*[_fetch_exchange(self._client, p) for p in paths])
        else:
            async with httpx.AsyncClient() as http:
                results = await asyncio.gather(*[_fetch_exchange(http, p) for p in paths])

        combined: list[RawIntradayQuote] = []
        for exchange_quotes in results:
            combined.extend(exchange_quotes)
        return combined

    async def fetch_indices(self) -> list[RawIntradayIndexQuote]:
        """Fetch live quotes for Vietnam's 3 active canonical benchmark indices in one POST."""
        headers = {
            "User-Agent": self._settings.user_agent,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        body = {"indexIds": list(_SSI_INDEX_IDS)}

        if self._client is not None:
            payload = await request_json_with_backoff(
                self._client,
                "POST",
                self._settings.ssi_index_url,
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
                    self._settings.ssi_index_url,
                    headers=headers,
                    json_body=body,
                    timeout_seconds=self._settings.request_timeout_seconds,
                    retry_attempts=self._settings.retry_attempts,
                    backoff_seconds=self._settings.retry_backoff_seconds,
                )
        return parse_ssi_index_payload(payload)


__all__ = ["SsiBoardProvider", "parse_ssi_index_payload", "parse_ssi_payload"]
