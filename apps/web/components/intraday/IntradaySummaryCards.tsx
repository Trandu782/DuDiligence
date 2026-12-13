"use client";

import { Card } from "@/components/ui/Card";
import {
  formatCompactShares,
  formatCompactVndValue,
  formatSignedCompactShares,
  type IntradayAnalyticsBlocks,
} from "@/lib/intraday";

export function IntradaySummaryCards({
  blocks,
}: {
  blocks: IntradayAnalyticsBlocks;
}) {
  const { breadth, liquidity, foreign_flow: foreign } = blocks;
  const total = Math.max(breadth.total_tickers, breadth.advancers + breadth.unchanged + breadth.decliners);
  const advPct = total > 0 ? (breadth.advancers / total) * 100 : 0;
  const unchPct = total > 0 ? (breadth.unchanged / total) * 100 : 0;
  const decPct = total > 0 ? (breadth.decliners / total) * 100 : 0;

  const netTone =
    foreign.net_volume > 0
      ? "text-positive"
      : foreign.net_volume < 0
        ? "text-negative"
        : "text-fg-secondary";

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

        <div className="flex items-baseline justify-between gap-2 font-mono text-sm tabular-nums">
          <span className="text-positive">
            {breadth.advancers} <span className="text-xs text-fg-muted">Up</span>
          </span>
          <span className="text-amber-600 dark:text-amber-400">
            {breadth.unchanged} <span className="text-xs text-fg-muted">Ref</span>
          </span>
          <span className="text-negative">
            {breadth.decliners} <span className="text-xs text-fg-muted">Down</span>
          </span>
        </div>

        <div
          className="flex h-2 w-full overflow-hidden rounded-full bg-raised"
          role="img"
          aria-label={`Breadth: ${breadth.advancers} advancers, ${breadth.unchanged} unchanged, ${breadth.decliners} decliners`}
        >
          {advPct > 0 && (
            <div className="bg-positive transition-all duration-300" style={{ width: `${advPct}%` }} />
          )}
          {unchPct > 0 && (
            <div
              className="bg-amber-500 transition-all duration-300"
              style={{ width: `${unchPct}%` }}
            />
          )}
          {decPct > 0 && (
            <div className="bg-negative transition-all duration-300" style={{ width: `${decPct}%` }} />
          )}
        </div>

        <div className="flex items-center justify-between text-xs">
          <span className="font-mono tabular-nums text-fuchsia-600 dark:text-fuchsia-400">
            Ceiling: {breadth.ceiling_hits}
          </span>
          <span className="font-mono tabular-nums text-cyan-600 dark:text-cyan-400">
            Floor: {breadth.floor_hits}
          </span>
        </div>
      </Card>

      {/* Session Liquidity */}
      <Card compact className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-medium uppercase tracking-wider text-fg-secondary">
            Session Liquidity
          </h2>
          <span className="font-mono text-xs text-fg-muted">499 Universe</span>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <p className="text-xs text-fg-muted">Traded Value</p>
            <p className="mt-0.5 font-mono text-lg font-medium tabular-nums text-fg">
              {formatCompactVndValue(liquidity.total_value)}{" "}
              <span className="text-xs font-normal text-fg-muted">VND</span>
            </p>
          </div>
          <div>
            <p className="text-xs text-fg-muted">Matched Volume</p>
            <p className="mt-0.5 font-mono text-lg font-medium tabular-nums text-fg">
              {formatCompactShares(liquidity.total_volume)}{" "}
              <span className="text-xs font-normal text-fg-muted">shs</span>
            </p>
          </div>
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

        <div>
          <p className="text-xs text-fg-muted">Net Volume</p>
          <p className={`mt-0.5 font-mono text-lg font-medium tabular-nums ${netTone}`}>
            {formatSignedCompactShares(foreign.net_volume)}{" "}
            <span className="text-xs font-normal text-fg-muted">shs</span>
          </p>
        </div>

        <div className="flex items-center justify-between font-mono text-xs tabular-nums text-fg-secondary">
          <span>
            Buy: <span className="text-positive">{formatCompactShares(foreign.buy_volume)}</span>
          </span>
          <span>
            Sell: <span className="text-negative">{formatCompactShares(foreign.sell_volume)}</span>
          </span>
        </div>
      </Card>
    </div>
  );
}
