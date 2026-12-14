"""Isolated batch board providers for the real-time intraday engine."""

from __future__ import annotations

from data.v2.intraday.providers.base import (
    IntradayBoardProvider,
    IntradayProviderError,
)
from data.v2.intraday.providers.failover import FailoverIntradayProvider
from data.v2.intraday.providers.ssi_board import (
    SsiBoardProvider,
    parse_ssi_index_payload,
    parse_ssi_payload,
)
from data.v2.intraday.providers.vci_board import (
    VciBoardProvider,
    parse_vci_index_payload,
    parse_vci_payload,
)
from data.v2.intraday.providers.vps_board import (
    VpsBoardProvider,
    parse_vps_index_payload,
    parse_vps_payload,
)

__all__ = [
    "FailoverIntradayProvider",
    "IntradayBoardProvider",
    "IntradayProviderError",
    "SsiBoardProvider",
    "VciBoardProvider",
    "VpsBoardProvider",
    "parse_ssi_index_payload",
    "parse_ssi_payload",
    "parse_vci_index_payload",
    "parse_vci_payload",
    "parse_vps_index_payload",
    "parse_vps_payload",
]
