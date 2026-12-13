"""Shared async HTTP helpers, type coercion, and protocol for intraday board providers."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

import httpx

from data.v2.intraday.schemas import RawIntradayQuote

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})


class IntradayProviderError(RuntimeError):
    """Raised when an intraday batch provider fails or returns invalid data."""


class IntradayBoardProvider(Protocol):
    """Protocol implemented by every isolated batch intraday board provider."""

    provider_id: str

    async def fetch_batch(
        self,
        symbols: Sequence[str],
        *,
        exchanges: frozenset[str] = frozenset({"HOSE"}),
    ) -> list[RawIntradayQuote]:
        """Fetch normalized quotes for ``symbols`` in as few batch requests as possible."""
        ...


def safe_float(value: Any, default: float = 0.0) -> float:
    """Coerce a provider scalar (int, float, numeric string) into a finite float."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value) if value == value else default
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned or cleaned in {"-", "--", "ATO", "ATC", "null", "None"}:
            return default
        try:
            parsed = float(cleaned)
            return parsed if parsed == parsed else default
        except ValueError:
            return default
    return default


def safe_int(value: Any, default: int = 0) -> int:
    """Coerce a provider scalar into a rounded integer."""
    parsed = safe_float(value, default=float(default))
    return round(parsed)


def chunk_symbols(symbols: Sequence[str], batch_size: int) -> list[list[str]]:
    """Split ``symbols`` into deterministic chunks of at most ``batch_size`` items."""
    size = max(1, batch_size)
    normalized = [s.strip().upper() for s in symbols if s and s.strip()]
    return [normalized[i : i + size] for i in range(0, len(normalized), size)]


async def request_json_with_backoff(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    json_body: Any = None,
    timeout_seconds: float = 5.0,
    retry_attempts: int = 2,
    backoff_seconds: float = 0.25,
) -> Any:
    """Perform an async HTTP request with exponential backoff on 429/5xx/network errors."""
    last_error: Exception | None = None
    attempts = max(0, retry_attempts) + 1

    for attempt in range(attempts):
        try:
            response = await client.request(
                method,
                url,
                headers=headers,
                json=json_body,
                timeout=timeout_seconds,
            )
            if response.status_code in RETRYABLE_STATUS_CODES:
                last_error = IntradayProviderError(
                    f"HTTP {response.status_code} from {url}"
                )
                if attempt < attempts - 1:
                    await asyncio.sleep(backoff_seconds * (2**attempt))
                    continue
                raise last_error
            if response.status_code >= 400:
                raise IntradayProviderError(
                    f"HTTP {response.status_code} from {url}"
                )
            try:
                return response.json()
            except ValueError as exc:
                raise IntradayProviderError(
                    f"Invalid JSON payload from {url}: {exc}"
                ) from exc
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = exc
            if attempt < attempts - 1:
                await asyncio.sleep(backoff_seconds * (2**attempt))
                continue
            raise IntradayProviderError(
                f"Transport error calling {url}: {exc}"
            ) from exc

    raise IntradayProviderError(f"Request failed for {url}: {last_error}")


__all__ = [
    "RETRYABLE_STATUS_CODES",
    "IntradayBoardProvider",
    "IntradayProviderError",
    "chunk_symbols",
    "request_json_with_backoff",
    "safe_float",
    "safe_int",
]
