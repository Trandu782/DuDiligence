"""Priority-ordered failover wrapper across VPS -> SSI iBoard -> VCI."""

from __future__ import annotations

import logging
from collections.abc import Sequence

import httpx

from data.v2.intraday.config import IntradaySettings
from data.v2.intraday.providers.base import IntradayBoardProvider, IntradayProviderError
from data.v2.intraday.providers.ssi_board import SsiBoardProvider
from data.v2.intraday.providers.vci_board import VciBoardProvider
from data.v2.intraday.providers.vps_board import VpsBoardProvider
from data.v2.intraday.schemas import RawIntradayIndexQuote, RawIntradayQuote

logger = logging.getLogger(__name__)


class FailoverIntradayProvider:
    """Tries configured batch board providers in priority order until one succeeds."""

    def __init__(self, providers: Sequence[IntradayBoardProvider]) -> None:
        if not providers:
            raise ValueError("FailoverIntradayProvider requires at least one provider.")
        self._providers: tuple[IntradayBoardProvider, ...] = tuple(providers)

    @classmethod
    def default(
        cls,
        settings: IntradaySettings,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> FailoverIntradayProvider:
        """Build the default VPS -> SSI iBoard -> VCI failover chain."""
        return cls(
            [
                VpsBoardProvider(settings, client=client),
                SsiBoardProvider(settings, client=client),
                VciBoardProvider(settings, client=client),
            ]
        )

    @property
    def provider_ids(self) -> tuple[str, ...]:
        """Return the ordered provider IDs in this failover chain."""
        return tuple(p.provider_id for p in self._providers)

    async def fetch_batch(
        self,
        symbols: Sequence[str],
        *,
        exchanges: frozenset[str] = frozenset({"HOSE"}),
    ) -> tuple[str, list[RawIntradayQuote]]:
        """Fetch quotes from the first healthy provider; raise if all fail."""
        errors: list[str] = []
        for provider in self._providers:
            try:
                quotes = await provider.fetch_batch(symbols, exchanges=exchanges)
                if quotes:
                    return provider.provider_id, quotes
                errors.append(f"{provider.provider_id}: returned empty quote list")
            except Exception as exc:
                logger.warning(
                    "Intraday provider %s failed: %s", provider.provider_id, exc
                )
                errors.append(f"{provider.provider_id}: {exc}")

        raise IntradayProviderError(
            "All intraday providers failed: " + "; ".join(errors)
        )

    async def fetch_indices(self) -> tuple[str, list[RawIntradayIndexQuote]]:
        """Fetch benchmark indices from the first healthy provider; raise if all fail."""
        errors: list[str] = []
        for provider in self._providers:
            fetcher = getattr(provider, "fetch_indices", None)
            if fetcher is None:
                continue
            try:
                indices = await fetcher()
                if indices:
                    return provider.provider_id, indices
                errors.append(f"{provider.provider_id}: returned empty index list")
            except Exception as exc:
                logger.warning(
                    "Intraday index provider %s failed: %s", provider.provider_id, exc
                )
                errors.append(f"{provider.provider_id}: {exc}")

        detail = "; ".join(errors) or "no index providers configured"
        raise IntradayProviderError(f"All intraday index providers failed: {detail}")


__all__ = ["FailoverIntradayProvider"]
