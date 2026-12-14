"use client";

import { memo } from "react";

import { Card } from "@/components/ui/Card";
import {
  formatCompactShares,
  formatCompactVndValue,
  formatSignedCompactShares,
  type BreadthBlock,
  type ExchangeAnalyticsBlock,
  type ForeignFlowBlock,
  type IntradayAnalyticsBlocks,
  type LiquidityBlock,
} from "@/lib/intraday";

const EXCHANGES: ReadonlyArray<{ key: "HOSE" | "HNX" | "UPCOM"; label: string }> = [
  { key: "HOSE", label: "HOSE" },
  { key: "HNX", label: "HNX" },
  { key: "UPCOM", label: "UPCoM" },
];

const EMPTY_BREADTH: BreadthBlock = {
  advancers: 0,
  decliners: 0,
  unchanged: 0,
  ceiling_hits: 0,
  floor_hits: 0,
  total_tickers: 0,
};

const EMPTY_LIQUIDITY: LiquidityBlock = {
  total_volume: 0,
  total_value: 0,
};

const EMPTY_FOREIGN: ForeignFlowBlock = {
  buy_volume: 0,
  sell_volume: 0,
  net_volume: 0,
  estimated_net_value: 0,
};

const EMPTY_EXCHANGE: ExchangeAnalyticsBlock = {
  breadth: EMPTY_BREADTH,
  liquidity: EMPTY_LIQUIDITY,
  foreign_flow: EMPTY_FOREIGN,
};

function getNetTone(netVolume: number): string {
  if (netVolume > 0) return "text-positive";
  if (netVolume < 0) return "text-negative";
  return "text-fg-secondary";
}

export const IntradaySummaryCards = memo(function IntradaySummaryCards({
  blocks,
}: {
  blocks: IntradayAnalyticsBlocks;
}) {
  const { breadth, liquidity, foreign_flow: foreign, by_exchange: byExchange } = blocks;

  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
      {/* Market Breadth */}
      <Card compact className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-medium uppercase tracking-wider text-fg-secondary">
            Market Breadth
          </h2>
          <span className="font-mono text-xs tabular-nums text-fg-muted">
            {breadth.total_tickers} tickers
          </span>
        </div>

        <div className="divide-y divide-hairline">
          {EXCHANGES.map(({ key, label }) => {
            const exBreadth = (byExchange?.[key] ?? EMPTY_EXCHANGE).breadth;
            const total = Math.max(
              exBreadth.total_tickers,
              exBreadth.advancers + exBreadth.unchanged + exBreadth.decliners,
            );
            const advPct = total > 0 ? (exBreadth.advancers / total) * 100 : 0;
            const unchPct = total > 0 ? (exBreadth.unchanged / total) * 100 : 0;
            const decPct = total > 0 ? (exBreadth.decliners / total) * 100 : 0;

            return (
              <div key={key} className="space-y-1.5 py-2 first:pt-0 last:pb-0">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono font-medium text-fg">{label}</span>
                    <span className="font-mono text-[11px] tabular-nums text-fg-muted">
                      ({exBreadth.total_tickers})
                    </span>
                  </div>
                  <div className="flex items-center gap-2 font-mono tabular-nums">
                    <span className="text-positive" title="Advancers">
                      {exBreadth.advancers}
                    </span>
                    <span className="text-amber-600 dark:text-amber-400" title="Unchanged">
                      {exBreadth.unchanged}
                    </span>
                    <span className="text-negative" title="Decliners">
                      {exBreadth.decliners}
                    </span>
                    <span className="text-fg-muted">·</span>
                    <span
                      className="text-fuchsia-600 dark:text-fuchsia-400"
                      title="Ceiling hits"
                    >
                      {exBreadth.ceiling_hits}
                    </span>
                    <span className="text-cyan-600 dark:text-cyan-400" title="Floor hits">
                      {exBreadth.floor_hits}
                    </span>
                  </div>
                </div>
                <div
                  className="flex h-1.5 w-full overflow-hidden rounded-full bg-raised"
                  role="img"
                  aria-label={`${label} breadth: ${exBreadth.advancers} advancers, ${exBreadth.unchanged} unchanged, ${exBreadth.decliners} decliners`}
                >
                  {advPct > 0 && (
                    <div
                      className="bg-positive transition-all duration-300"
                      style={{ width: `${advPct}%` }}
                    />
                  )}
                  {unchPct > 0 && (
                    <div
                      className="bg-amber-500 transition-all duration-300"
                      style={{ width: `${unchPct}%` }}
                    />
                  )}
                  {decPct > 0 && (
                    <div
                      className="bg-negative transition-all duration-300"
                      style={{ width: `${decPct}%` }}
                    />
                  )}
                </div>
              </div>
            );
          })}
        </div>

        <div className="flex items-center justify-end gap-2 font-mono text-[10px] text-fg-muted">
          <span className="text-positive">Up</span>
          <span className="text-amber-600 dark:text-amber-400">Ref</span>
          <span className="text-negative">Down</span>
          <span>·</span>
          <span className="text-fuchsia-600 dark:text-fuchsia-400">Ceil</span>
          <span className="text-cyan-600 dark:text-cyan-400">Floor</span>
        </div>
      </Card>

      {/* Session Liquidity */}
      <Card compact className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-medium uppercase tracking-wider text-fg-secondary">
            Session Liquidity
          </h2>
          <span className="font-mono text-xs tabular-nums text-fg-muted">
            {formatCompactVndValue(liquidity.total_value)} VND
          </span>
        </div>

        <div className="grid grid-cols-3 text-[11px] text-fg-muted">
          <span>Exchange</span>
          <span className="text-right">Value (VND)</span>
          <span className="text-right">Volume</span>
        </div>

        <div className="divide-y divide-hairline">
          {EXCHANGES.map(({ key, label }) => {
            const exLiq = (byExchange?.[key] ?? EMPTY_EXCHANGE).liquidity;
            return (
              <div
                key={key}
                className="grid grid-cols-3 items-baseline py-2 text-sm first:pt-0 last:pb-0"
              >
                <span className="font-mono text-xs font-medium text-fg">{label}</span>
                <span className="text-right font-mono font-medium tabular-nums text-fg">
                  {formatCompactVndValue(exLiq.total_value)}
                </span>
                <span className="text-right font-mono text-xs tabular-nums text-fg-secondary">
                  {formatCompactShares(exLiq.total_volume)}
                </span>
              </div>
            );
          })}
        </div>
      </Card>

      {/* Foreign Flow */}
      <Card compact className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-medium uppercase tracking-wider text-fg-secondary">
            Foreign Flow
          </h2>
          <span className="font-mono text-xs tabular-nums text-fg-muted">
            Est. {formatCompactVndValue(foreign.estimated_net_value)} VND
          </span>
        </div>

        <div className="grid grid-cols-3 text-[11px] text-fg-muted">
          <span>Exchange</span>
          <span className="text-right">Net Vol</span>
          <span className="text-right">Buy / Sell</span>
        </div>

        <div className="divide-y divide-hairline">
          {EXCHANGES.map(({ key, label }) => {
            const exForeign = (byExchange?.[key] ?? EMPTY_EXCHANGE).foreign_flow;
            return (
              <div
                key={key}
                className="grid grid-cols-3 items-baseline py-2 text-sm first:pt-0 last:pb-0"
              >
                <span className="font-mono text-xs font-medium text-fg">{label}</span>
                <span
                  className={`text-right font-mono font-medium tabular-nums ${getNetTone(
                    exForeign.net_volume,
                  )}`}
                >
                  {formatSignedCompactShares(exForeign.net_volume)}
                </span>
                <span className="text-right font-mono text-[11px] tabular-nums text-fg-muted">
                  <span className="text-positive">{formatCompactShares(exForeign.buy_volume)}</span>
                  <span className="mx-0.5">/</span>
                  <span className="text-negative">
                    {formatCompactShares(exForeign.sell_volume)}
                  </span>
                </span>
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
});
