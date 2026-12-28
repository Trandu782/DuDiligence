"""Pure, pre-aggregated intraday analytics computed once per poll cycle.

Computing breadth, liquidity, foreign flow, per-exchange rollups, and sector
summaries inside the pure snapshot reducer avoids O(N) re-aggregation on every
HTTP request.
"""

from __future__ import annotations

from collections.abc import Mapping

from data.v2.intraday.schemas import (
    BreadthBlock,
    ExchangeAnalyticsBlock,
    ForeignFlowBlock,
    IntradayAnalyticsBlocks,
    IntradayQuote,
    LiquidityBlock,
    SectorSummaryItem,
)

UNCLASSIFIED_SECTOR = "Unclassified"
CANONICAL_EXCHANGES = ("HOSE", "UPCOM")


def normalize_exchange_key(exchange: str | None) -> str:
    """Normalize exchange names to canonical uppercase keys (``HSX``/``HNX`` -> ``HOSE``)."""
    key = (exchange or "").strip().upper()
    if key in {"HSX", "HNX"}:
        return "HOSE"
    if key == "UPCOM":
        return "UPCOM"
    return key


class _RollupAcc:
    """Mutable accumulator for breadth, liquidity, and foreign flow."""

    __slots__ = (
        "advancers",
        "ceiling_hits",
        "decliners",
        "estimated_net_value",
        "floor_hits",
        "foreign_buy_vol",
        "foreign_net_vol",
        "foreign_sell_vol",
        "total_tickers",
        "total_value",
        "total_volume",
        "unchanged",
    )

    def __init__(self) -> None:
        self.advancers = 0
        self.decliners = 0
        self.unchanged = 0
        self.ceiling_hits = 0
        self.floor_hits = 0
        self.total_tickers = 0
        self.total_volume = 0
        self.total_value = 0.0
        self.foreign_buy_vol = 0
        self.foreign_sell_vol = 0
        self.foreign_net_vol = 0
        self.estimated_net_value = 0.0

    def add(self, quote: IntradayQuote, est_net_val: float) -> None:
        self.total_tickers += 1
        if quote.change > 0:
            self.advancers += 1
        elif quote.change < 0:
            self.decliners += 1
        else:
            self.unchanged += 1

        if quote.ceiling_price > 0 and quote.effective_price >= quote.ceiling_price:
            self.ceiling_hits += 1
        if quote.floor_price > 0 and quote.effective_price <= quote.floor_price:
            self.floor_hits += 1

        self.total_volume += quote.total_volume
        self.total_value += quote.total_value

        self.foreign_buy_vol += quote.foreign_buy_vol
        self.foreign_sell_vol += quote.foreign_sell_vol
        self.foreign_net_vol += quote.foreign_net_vol
        self.estimated_net_value += est_net_val

    def to_breadth(self) -> BreadthBlock:
        return BreadthBlock(
            advancers=self.advancers,
            decliners=self.decliners,
            unchanged=self.unchanged,
            ceiling_hits=self.ceiling_hits,
            floor_hits=self.floor_hits,
            total_tickers=self.total_tickers,
        )

    def to_liquidity(self) -> LiquidityBlock:
        return LiquidityBlock(
            total_volume=self.total_volume,
            total_value=round(self.total_value, 2),
        )

    def to_foreign_flow(self) -> ForeignFlowBlock:
        return ForeignFlowBlock(
            buy_volume=self.foreign_buy_vol,
            sell_volume=self.foreign_sell_vol,
            net_volume=self.foreign_net_vol,
            estimated_net_value=round(self.estimated_net_value, 2),
        )

    def to_exchange_block(self) -> ExchangeAnalyticsBlock:
        return ExchangeAnalyticsBlock(
            breadth=self.to_breadth(),
            liquidity=self.to_liquidity(),
            foreign_flow=self.to_foreign_flow(),
        )


def compute_analytics_blocks(
    quotes: Mapping[str, IntradayQuote],
) -> IntradayAnalyticsBlocks:
    """Compute breadth, liquidity, foreign flow, sector summary, and per-exchange rollups."""
    total_acc = _RollupAcc()
    exchange_acc: dict[str, _RollupAcc] = {ex: _RollupAcc() for ex in CANONICAL_EXCHANGES}

    # Per-sector accumulators: [count, adv, dec, unch, sum_change_pct, vol, val]
    sector_acc: dict[str, list[float]] = {}

    for quote in quotes.values():
        unit_price = quote.avg_price if quote.avg_price > 0 else quote.effective_price
        est_net_val = quote.foreign_net_vol * unit_price

        total_acc.add(quote, est_net_val)

        ex_key = normalize_exchange_key(quote.exchange)
        if ex_key:
            ex_bucket = exchange_acc.get(ex_key)
            if ex_bucket is None:
                ex_bucket = _RollupAcc()
                exchange_acc[ex_key] = ex_bucket
            ex_bucket.add(quote, est_net_val)

        sector_name = quote.sector or UNCLASSIFIED_SECTOR
        bucket = sector_acc.get(sector_name)
        if bucket is None:
            bucket = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
            sector_acc[sector_name] = bucket
        bucket[0] += 1
        if quote.change > 0:
            bucket[1] += 1
        elif quote.change < 0:
            bucket[2] += 1
        else:
            bucket[3] += 1
        bucket[4] += quote.change_pct
        bucket[5] += quote.total_volume
        bucket[6] += quote.total_value

    sector_summary = [
        SectorSummaryItem(
            sector=name,
            ticker_count=int(acc[0]),
            advancers=int(acc[1]),
            decliners=int(acc[2]),
            unchanged=int(acc[3]),
            avg_change_pct=round(acc[4] / acc[0], 4) if acc[0] > 0 else 0.0,
            total_volume=int(acc[5]),
            total_value=round(acc[6], 2),
        )
        for name, acc in sector_acc.items()
    ]
    sector_summary.sort(key=lambda item: (-item.total_value, item.sector))

    by_exchange = {name: acc.to_exchange_block() for name, acc in exchange_acc.items()}

    return IntradayAnalyticsBlocks(
        breadth=total_acc.to_breadth(),
        liquidity=total_acc.to_liquidity(),
        foreign_flow=total_acc.to_foreign_flow(),
        sector_summary=sector_summary,
        by_exchange=by_exchange,
    )


__all__ = [
    "CANONICAL_EXCHANGES",
    "UNCLASSIFIED_SECTOR",
    "compute_analytics_blocks",
    "normalize_exchange_key",
]
