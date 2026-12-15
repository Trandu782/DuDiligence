"use client";

import { memo, useEffect, useState } from "react";
import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { TooltipBox } from "@/components/charts/TooltipBox";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { XIcon } from "@/components/ui/Icons";
import {
  AXIS_TICK,
  CHART_COLORS,
  GRID_STROKE,
} from "@/lib/chart-theme";
import {
  fetchIntradayBars,
  formatCompactShares,
  formatCompactVndValue,
  formatMinuteTick,
  formatSignedChangePct,
  formatSignedCompactShares,
  formatSignedVnd,
  formatVndPrice,
  getPriceTone,
  type IntradayQuote,
  type MinuteBar,
  type VnPriceTone,
} from "@/lib/intraday";

const TONE_BADGE_MAP: Record<VnPriceTone, "accent" | "positive" | "negative" | "warn"> = {
  ceiling: "accent",
  floor: "accent",
  up: "positive",
  down: "negative",
  ref: "warn",
};

interface BarTooltipProps {
  active?: boolean;
  payload?: Array<{
    payload?: {
      timeLabel: string;
      open: number;
      high: number;
      low: number;
      close: number;
      volume: number;
      isProvisional: boolean;
    };
  }>;
}

function IntradayBarTooltip({ active, payload }: BarTooltipProps) {
  const row = payload?.[0]?.payload;
  if (!active || !row) return null;
  return (
    <TooltipBox>
      <div className="flex items-center justify-between gap-3">
        <span className="font-mono font-medium text-fg">{row.timeLabel}</span>
        <span className="text-[10px] uppercase text-fg-muted">
          {row.isProvisional ? "Provisional" : "Settled"}
        </span>
      </div>
      <div className="mt-1 space-y-0.5 font-mono tabular-nums text-fg-secondary">
        <p>Close: {formatVndPrice(row.close)} VND</p>
        <p>
          H/L: {formatVndPrice(row.high)} / {formatVndPrice(row.low)}
        </p>
        <p>Vol: {formatCompactShares(row.volume)} shs</p>
      </div>
    </TooltipBox>
  );
}

export const IntradayTickerDrawer = memo(function IntradayTickerDrawer({
  quote,
  asOf,
  onClose,
}: {
  quote: IntradayQuote | null;
  asOf: string | null;
  onClose: () => void;
}) {
  const [bars, setBars] = useState<MinuteBar[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const symbol = quote?.symbol ?? null;

  useEffect(() => {
    if (!symbol) return;
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [symbol, onClose]);

  useEffect(() => {
    if (!symbol) {
      setBars([]);
      setError(null);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    fetchIntradayBars(symbol, controller.signal)
      .then((res) => {
        setBars(res.bars);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Failed to load minute bars");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [symbol, asOf]);

  if (!quote) {
    return null;
  }

  const companyName = quote.company_name?.trim() || null;
  const tone = getPriceTone(quote);
  const chartData = bars.map((bar) => ({
    minuteTs: bar.minute_ts,
    timeLabel: formatMinuteTick(bar.minute_ts),
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
    volume: bar.volume,
    isProvisional: bar.is_provisional,
  }));

  const lineStroke =
    tone === "up" || tone === "ceiling"
      ? CHART_COLORS.minVariance
      : tone === "down" || tone === "floor"
        ? CHART_COLORS.drawdown
        : CHART_COLORS.tangency;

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

          {/* Current-session 1-minute chart */}
          <Card compact className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-medium text-fg">Current-Session 1m Intraday</h3>
              <span className="font-mono text-xs tabular-nums text-fg-muted">
                {bars.length} {bars.length === 1 ? "bar" : "bars"}
              </span>
            </div>

            {error && <p className="text-xs text-negative">{error}</p>}

            {!error && loading && bars.length === 0 && (
              <p className="py-12 text-center text-xs text-fg-muted">
                Loading 1-minute bars...
              </p>
            )}

            {!error && !loading && chartData.length === 0 && (
              <p className="py-12 text-center text-xs text-fg-muted">
                No 1-minute bars recorded yet for the current session.
              </p>
            )}

            {chartData.length > 0 && (
              <div
                role="img"
                aria-label={`${quote.symbol} 1-minute intraday price and volume chart`}
              >
                <ResponsiveContainer width="100%" height={260}>
                  <ComposedChart
                    data={chartData}
                    margin={{ top: 8, right: 12, bottom: 4, left: 4 }}
                  >
                    <CartesianGrid stroke={GRID_STROKE} strokeDasharray="3 3" />
                    <XAxis
                      dataKey="timeLabel"
                      tick={AXIS_TICK}
                      minTickGap={24}
                      tickLine={false}
                      axisLine={false}
                    />
                    <YAxis
                      yAxisId="price"
                      domain={["auto", "auto"]}
                      tick={AXIS_TICK}
                      tickFormatter={(v: number) => formatVndPrice(v)}
                      width={56}
                      tickLine={false}
                      axisLine={false}
                    />
                    <YAxis
                      yAxisId="vol"
                      orientation="right"
                      hide
                      domain={[0, (max: number) => Math.max(max * 4, 1)]}
                    />
                    <Tooltip content={<IntradayBarTooltip />} />
                    {quote.ref_price > 0 && (
                      <ReferenceLine
                        yAxisId="price"
                        y={quote.ref_price}
                        stroke={CHART_COLORS.tangency}
                        strokeDasharray="4 4"
                      />
                    )}
                    <Bar
                      yAxisId="vol"
                      dataKey="volume"
                      fill={CHART_COLORS.cloud}
                      fillOpacity={0.25}
                      isAnimationActive={false}
                    />
                    <Area
                      yAxisId="price"
                      type="monotone"
                      dataKey="close"
                      stroke={lineStroke}
                      strokeWidth={2}
                      fill={lineStroke}
                      fillOpacity={0.12}
                      isAnimationActive={false}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
});
