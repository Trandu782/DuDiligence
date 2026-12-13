"""Pure, pre-aggregated intraday analytics computed once per poll cycle.

Computing breadth, liquidity, foreign flow, and sector summaries inside the
pure snapshot reducer avoids O(N) re-aggregation on every HTTP request.
"""

from __future__ import annotations

from collections.abc import Mapping

from data.v2.intraday.schemas import (
    BreadthBlock,
    ForeignFlowBlock,
    IntradayAnalyticsBlocks,
    IntradayQuote,
    LiquidityBlock,
    SectorSummaryItem,
)

UNCLASSIFIED_SECTOR = "Unclassified"


def compute_analytics_blocks(
    quotes: Mapping[str, IntradayQuote],
) -> IntradayAnalyticsBlocks:
    """Compute breadth, liquidity, foreign flow, and sector summary from ``quotes``."""
    advancers = 0
    decliners = 0
    unchanged = 0
    ceiling_hits = 0
    floor_hits = 0

    total_volume = 0
    total_value = 0.0

    foreign_buy_vol = 0
    foreign_sell_vol = 0
    foreign_net_vol = 0
    estimated_net_value = 0.0

    # Per-sector accumulators: [count, adv, dec, unch, sum_change_pct, vol, val]
    sector_acc: dict[str, list[float]] = {}

    for quote in quotes.values():
        if quote.change > 0:
            advancers += 1
        elif quote.change < 0:
            decliners += 1
        else:
            unchanged += 1

        if quote.ceiling_price > 0 and quote.effective_price >= quote.ceiling_price:
            ceiling_hits += 1
        if quote.floor_price > 0 and quote.effective_price <= quote.floor_price:
            floor_hits += 1

        total_volume += quote.total_volume
        total_value += quote.total_value

        foreign_buy_vol += quote.foreign_buy_vol
        foreign_sell_vol += quote.foreign_sell_vol
        foreign_net_vol += quote.foreign_net_vol
        unit_price = quote.avg_price if quote.avg_price > 0 else quote.effective_price
        estimated_net_value += quote.foreign_net_vol * unit_price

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

    return IntradayAnalyticsBlocks(
        breadth=BreadthBlock(
            advancers=advancers,
            decliners=decliners,
            unchanged=unchanged,
            ceiling_hits=ceiling_hits,
            floor_hits=floor_hits,
            total_tickers=len(quotes),
        ),
        liquidity=LiquidityBlock(
            total_volume=total_volume,
            total_value=round(total_value, 2),
        ),
        foreign_flow=ForeignFlowBlock(
            buy_volume=foreign_buy_vol,
            sell_volume=foreign_sell_vol,
            net_volume=foreign_net_vol,
            estimated_net_value=round(estimated_net_value, 2),
        ),
        sector_summary=sector_summary,
    )


__all__ = ["UNCLASSIFIED_SECTOR", "compute_analytics_blocks"]
