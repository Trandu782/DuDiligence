"use client";

import { memo, useEffect, useMemo } from "react";

import { StockPriceChart } from "@/components/charts/StockPriceChart";
import { IntradayOrderBook } from "@/components/intraday/IntradayOrderBook";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { XIcon } from "@/components/ui/Icons";
import {
  formatCompactShares,
  formatCompactVndValue,
  formatSignedChangePct,
  formatSignedCompactShares,
  formatSignedVnd,
  formatVndPrice,
  getPriceTone,
  type IntradayQuote,
  type VnPriceTone,
} from "@/lib/intraday";

const TONE_BADGE_MAP: Record<VnPriceTone, "accent" | "positive" | "negative" | "warn"> = {
  ceiling: "accent",
  floor: "accent",
  up: "positive",
  down: "negative",
  ref: "warn",
};

export const IntradayTickerDrawer = memo(function IntradayTickerDrawer({
  quote,
  asOf,
  onClose,
}: {
  quote: IntradayQuote | null;
  asOf: string | null;
  onClose: () => void;
}) {
  const symbol = quote?.symbol ?? null;
  const highPrice = quote?.high_price;
  const lowPrice = quote?.low_price;
  const effectivePrice = quote?.effective_price;
  const totalVolume = quote?.total_volume;
  const refPrice = quote?.ref_price;
  const updatedAt = quote?.updated_at;

  const liveQuote = useMemo(
    () =>
      symbol
        ? {
            high: highPrice,
            low: lowPrice,
            close: effectivePrice,
            total_volume: totalVolume,
            ref_price: refPrice,
            updated_at: updatedAt,
          }
        : null,
    [symbol, highPrice, lowPrice, effectivePrice, totalVolume, refPrice, updatedAt],
  );

  useEffect(() => {
    if (!symbol) return;
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [symbol, onClose]);

  if (!quote) {
    return null;
  }

  const companyName = quote.company_name?.trim() || null;
  const tone = getPriceTone(quote);

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="presentation">
      <button
        type="button"
        aria-label="Close intraday ticker details"
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-black/50 backdrop-blur-[2px] transition-opacity duration-150 ease-unslop"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`${quote.symbol} intraday detail`}
        className="relative h-full w-full max-w-2xl overflow-y-auto overscroll-contain border-l border-hairline bg-surface shadow-2xl"
      >
        <div className="sticky top-0 z-20 flex items-start justify-between gap-3 border-b border-hairline bg-surface px-5 pt-[calc(1rem+env(safe-area-inset-top))] pb-3">
          <div className="min-w-0 flex-1 space-y-0.5">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-mono text-base font-medium text-fg">{quote.symbol}</h2>
              <Badge tone="neutral">{quote.exchange}</Badge>
              {quote.sector && <span className="text-xs text-fg-secondary">{quote.sector}</span>}
              <Badge tone={quote.is_provisional ? "warn" : "positive"}>
                {quote.is_provisional ? "Provisional" : "Settled"}
              </Badge>
            </div>
            {companyName && (
              <p className="truncate text-xs text-fg-secondary" title={companyName}>
                {companyName}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close intraday ticker details"
            className="inline-flex shrink-0 min-h-[40px] min-w-[40px] items-center justify-center rounded-lg text-fg-muted transition-colors duration-150 ease-unslop hover:bg-raised hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:min-h-[32px] md:min-w-[32px]"
          >
            <XIcon size={16} />
          </button>
        </div>

        <div className="space-y-5 px-5 pt-4 pb-[calc(1.5rem+env(safe-area-inset-bottom))]">
          {/* Headline Price */}
          <div className="flex flex-wrap items-baseline justify-between gap-3">
            <div className="flex items-baseline gap-3">
              <span className="font-mono text-2xl font-semibold tabular-nums text-fg">
                {formatVndPrice(quote.effective_price)}{" "}
                <span className="text-xs font-normal text-fg-muted">VND</span>
              </span>
              <Badge tone={TONE_BADGE_MAP[tone]}>
                {formatSignedVnd(quote.change)} ({formatSignedChangePct(quote.change_pct, 2)})
              </Badge>
            </div>
            <div className="flex items-center gap-3 font-mono text-xs tabular-nums">
              <span className="text-fuchsia-600 dark:text-fuchsia-400">
                Ceil {formatVndPrice(quote.ceiling_price)}
              </span>
              <span className="text-amber-600 dark:text-amber-400">
                Ref {formatVndPrice(quote.ref_price)}
              </span>
              <span className="text-cyan-600 dark:text-cyan-400">
                Floor {formatVndPrice(quote.floor_price)}
              </span>
            </div>
          </div>

          {/* Intraday Metrics Grid */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <Card compact>
              <p className="text-xs text-fg-muted">High / Low</p>
              <p className="mt-1 font-mono text-sm tabular-nums text-fg">
                {formatVndPrice(quote.high_price)} / {formatVndPrice(quote.low_price)}
              </p>
            </Card>
            <Card compact>
              <p className="text-xs text-fg-muted">Average Price</p>
              <p className="mt-1 font-mono text-sm tabular-nums text-fg">
                {formatVndPrice(quote.avg_price)} VND
              </p>
            </Card>
            <Card compact>
              <p className="text-xs text-fg-muted">Last Matched Vol</p>
              <p className="mt-1 font-mono text-sm tabular-nums text-fg">
                {formatCompactShares(quote.matched_volume)} shs
              </p>
            </Card>
            <Card compact>
              <p className="text-xs text-fg-muted">Session Volume</p>
              <p className="mt-1 font-mono text-sm tabular-nums text-fg">
                {formatCompactShares(quote.total_volume)} shs
              </p>
            </Card>
            <Card compact>
              <p className="text-xs text-fg-muted">Traded Value</p>
              <p className="mt-1 font-mono text-sm tabular-nums text-fg">
                {formatCompactVndValue(quote.total_value)} VND
              </p>
            </Card>
            <Card compact>
              <p className="text-xs text-fg-muted">Foreign Net (B / S)</p>
              <p className="mt-1 font-mono text-sm tabular-nums text-fg">
                {formatSignedCompactShares(quote.foreign_net_vol)}
                <span className="block text-[11px] text-fg-muted">
                  {formatCompactShares(quote.foreign_buy_vol)} /{" "}
                  {formatCompactShares(quote.foreign_sell_vol)}
                </span>
              </p>
            </Card>
          </div>

          {/* 3-level Bid / Ask Order Book */}
          <IntradayOrderBook quote={quote} />

          {/* Shared Candlestick + Volume + MA Price Chart */}
          <Card compact>
            <StockPriceChart
              symbol={quote.symbol}
              defaultTimeframe="1d"
              allowIntraday
              refPrice={quote.ref_price}
              liveQuote={liveQuote}
              refreshKey={asOf}
              height={320}
            />
          </Card>

          {/* Layout boundary reserved for a future matched-orders tape section */}
        </div>
      </div>
    </div>
  );
});
