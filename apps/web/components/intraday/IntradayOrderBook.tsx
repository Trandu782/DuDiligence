"use client";

import { Card } from "@/components/ui/Card";
import {
  formatCompactShares,
  formatVndPrice,
  getPriceTone,
  type IntradayQuote,
  type VnPriceTone,
} from "@/lib/intraday";

const TONE_TEXT_CLASS: Record<VnPriceTone, string> = {
  ceiling: "text-fuchsia-600 dark:text-fuchsia-400 font-medium",
  floor: "text-cyan-600 dark:text-cyan-400 font-medium",
  up: "text-positive",
  down: "text-negative",
  ref: "text-amber-600 dark:text-amber-400",
};

const ROW_INDICES = [0, 1, 2] as const;

function levelPriceToneClass(price: number, quote: IntradayQuote): string {
  if (!Number.isFinite(price) || price <= 0) {
    return "text-fg-muted";
  }
  const tone = getPriceTone({
    effective_price: price,
    ceiling_price: quote.ceiling_price,
    floor_price: quote.floor_price,
    change: quote.ref_price > 0 ? price - quote.ref_price : 0,
  });
  return TONE_TEXT_CLASS[tone];
}

export function IntradayOrderBook({ quote }: { quote: IntradayQuote }) {
  const bids = (quote.bid_levels ?? []).slice(0, 3);
  const asks = (quote.ask_levels ?? []).slice(0, 3);
  const hasLevels = bids.length > 0 || asks.length > 0;

  const maxVol = hasLevels
    ? Math.max(0, ...bids.map(([, vol]) => vol), ...asks.map(([, vol]) => vol))
    : 0;

  return (
    <Card compact className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-fg">Order Book (Top 3)</h3>
        <div className="flex items-center gap-3 text-[11px] font-medium text-fg-muted">
          <span>Bid</span>
          <span>Ask</span>
        </div>
      </div>

      {!hasLevels ? (
        <p className="py-4 text-center text-xs text-fg-muted">
          Order book unavailable (auction/closed)
        </p>
      ) : (
        <div className="overflow-hidden rounded-lg border border-hairline">
          <div className="grid grid-cols-2 divide-x divide-hairline border-b border-hairline bg-raised/60 text-[10px] font-medium uppercase tracking-wide text-fg-muted">
            <div className="flex items-center justify-between px-2.5 py-1.5">
              <span>Vol</span>
              <span>Bid Price</span>
            </div>
            <div className="flex items-center justify-between px-2.5 py-1.5">
              <span>Ask Price</span>
              <span>Vol</span>
            </div>
          </div>

          <div className="divide-y divide-hairline font-mono text-xs tabular-nums">
            {ROW_INDICES.map((idx) => {
              const bid = bids[idx];
              const ask = asks[idx];
              const bidPct = bid && maxVol > 0 ? Math.min(100, (bid[1] / maxVol) * 100) : 0;
              const askPct = ask && maxVol > 0 ? Math.min(100, (ask[1] / maxVol) * 100) : 0;

              return (
                <div key={idx} className="grid grid-cols-2 divide-x divide-hairline">
                  {/* Bid side (bar grows leftward from center divider) */}
                  <div className="relative flex items-center justify-between px-2.5 py-1.5">
                    {bidPct > 0 && (
                      <div
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-y-0 right-0 bg-positive/15 transition-[width] duration-150"
                        style={{ width: `${bidPct}%` }}
                      />
                    )}
                    <span className="relative z-10 text-fg-secondary">
                      {bid ? formatCompactShares(bid[1]) : "\u2014"}
                    </span>
                    <span
                      className={`relative z-10 ${
                        bid ? levelPriceToneClass(bid[0], quote) : "text-fg-muted"
                      }`}
                    >
                      {bid ? formatVndPrice(bid[0]) : "\u2014"}
                    </span>
                  </div>

                  {/* Ask side (bar grows rightward from center divider) */}
                  <div className="relative flex items-center justify-between px-2.5 py-1.5">
                    {askPct > 0 && (
                      <div
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-y-0 left-0 bg-negative/15 transition-[width] duration-150"
                        style={{ width: `${askPct}%` }}
                      />
                    )}
                    <span
                      className={`relative z-10 ${
                        ask ? levelPriceToneClass(ask[0], quote) : "text-fg-muted"
                      }`}
                    >
                      {ask ? formatVndPrice(ask[0]) : "\u2014"}
                    </span>
                    <span className="relative z-10 text-fg-secondary">
                      {ask ? formatCompactShares(ask[1]) : "\u2014"}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </Card>
  );
}
