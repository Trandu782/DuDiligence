"""Isolated configuration for the BETA real-time intraday engine.

All intraday settings live here so the feature can be toggled via
``INTRADAY_BETA_ENABLED=true`` (or ``VNOPT_INTRADAY_BETA_ENABLED=true``)
and removed without touching existing EOD settings or pipelines.
"""

from __future__ import annotations

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_VPS_BASE_URL = "https://bgapidatafeed.vps.com.vn/getliststockdata"
DEFAULT_VPS_INDEX_URL = "https://bgapidatafeed.vps.com.vn/getlistindexdetail"
DEFAULT_SSI_BASE_URL = "https://iboard-query.ssi.com.vn/stock/exchange"
DEFAULT_SSI_INDEX_URL = "https://iboard-query.ssi.com.vn/exchange-index/multiple"
DEFAULT_VCI_LIST_URL = "https://trading.vietcap.com.vn/api/price/symbols/getList"
DEFAULT_VCI_INDEX_URL = "https://trading.vietcap.com.vn/api/price/marketIndex/getList"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class IntradaySettings(BaseSettings):
    """Environment-driven settings for the isolated intraday streaming engine."""

    model_config = SettingsConfigDict(
        env_prefix="VNOPT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("INTRADAY_BETA_ENABLED", "VNOPT_INTRADAY_BETA_ENABLED"),
        description="Feature flag gating the intraday poller and endpoints.",
    )
    poll_interval_seconds: float = Field(
        default=5.0,
        ge=1.0,
        le=300.0,
        validation_alias=AliasChoices(
            "INTRADAY_POLL_INTERVAL_SECONDS", "VNOPT_INTRADAY_POLL_INTERVAL_SECONDS"
        ),
        description="Polling cadence in seconds during active ICT market sessions.",
    )
    request_timeout_seconds: float = Field(
        default=5.0,
        ge=0.5,
        le=30.0,
        validation_alias=AliasChoices(
            "INTRADAY_REQUEST_TIMEOUT_SECONDS", "VNOPT_INTRADAY_REQUEST_TIMEOUT_SECONDS"
        ),
        description="Per-request HTTP timeout in seconds for batch board fetches.",
    )
    refresh_cooldown_seconds: float = Field(
        default=3.0,
        ge=0.5,
        le=60.0,
        validation_alias=AliasChoices(
            "INTRADAY_REFRESH_COOLDOWN_SECONDS", "VNOPT_INTRADAY_REFRESH_COOLDOWN_SECONDS"
        ),
        description="Minimum cooldown between manual refresh triggers.",
    )
    vps_batch_size: int = Field(
        default=200,
        ge=1,
        le=250,
        description="Number of comma-separated symbols per VPS batch GET request.",
    )
    vci_batch_size: int = Field(
        default=250,
        ge=1,
        le=500,
        description="Number of symbols per VCI batch POST request.",
    )
    max_bars_per_symbol: int = Field(
        default=300,
        ge=10,
        le=600,
        description="Ring-buffer cap for current-session 1-minute bars per ticker.",
    )
    retry_attempts: int = Field(
        default=2,
        ge=0,
        le=5,
        description="Retry attempts with exponential backoff on HTTP 429/5xx.",
    )
    retry_backoff_seconds: float = Field(
        default=0.25,
        ge=0.0,
        le=5.0,
        description="Initial exponential backoff delay in seconds.",
    )

    vps_base_url: str = Field(
        default=DEFAULT_VPS_BASE_URL,
        validation_alias=AliasChoices("INTRADAY_VPS_BASE_URL", "VNOPT_INTRADAY_VPS_BASE_URL"),
    )
    vps_index_url: str = Field(
        default=DEFAULT_VPS_INDEX_URL,
        validation_alias=AliasChoices("INTRADAY_VPS_INDEX_URL", "VNOPT_INTRADAY_VPS_INDEX_URL"),
    )
    ssi_base_url: str = Field(
        default=DEFAULT_SSI_BASE_URL,
        validation_alias=AliasChoices("INTRADAY_SSI_BASE_URL", "VNOPT_INTRADAY_SSI_BASE_URL"),
    )
    ssi_index_url: str = Field(
        default=DEFAULT_SSI_INDEX_URL,
        validation_alias=AliasChoices("INTRADAY_SSI_INDEX_URL", "VNOPT_INTRADAY_SSI_INDEX_URL"),
    )
    vci_list_url: str = Field(
        default=DEFAULT_VCI_LIST_URL,
        validation_alias=AliasChoices("INTRADAY_VCI_LIST_URL", "VNOPT_INTRADAY_VCI_LIST_URL"),
    )
    vci_index_url: str = Field(
        default=DEFAULT_VCI_INDEX_URL,
        validation_alias=AliasChoices("INTRADAY_VCI_INDEX_URL", "VNOPT_INTRADAY_VCI_INDEX_URL"),
    )
    user_agent: str = Field(default=DEFAULT_USER_AGENT)


__all__ = [
    "DEFAULT_SSI_BASE_URL",
    "DEFAULT_SSI_INDEX_URL",
    "DEFAULT_USER_AGENT",
    "DEFAULT_VCI_INDEX_URL",
    "DEFAULT_VCI_LIST_URL",
    "DEFAULT_VPS_BASE_URL",
    "DEFAULT_VPS_INDEX_URL",
    "IntradaySettings",
]
