/**
 * Pure price-chart data mappers, timeframe date-range math, and SMA helpers.
 *
 * Intentionally free of browser globals, Next.js path aliases, and `lightweight-charts`
 * runtime imports so `node --test` can execute this module directly.
 */

export type PriceChartTimeframe = "1d" | "1m" | "3m" | "6m" | "1y" | "3y" | "5y";
export type EodTimeframe = Exclude<PriceChartTimeframe, "1d">;

export const EOD_TIMEFRAMES: readonly EodTimeframe[] = ["1m", "3m", "6m", "1y", "3y", "5y"];
export const MA_PERIODS = [10, 20, 50] as const;
export type MaPeriod = (typeof MA_PERIODS)[number];

/** Extra calendar days fetched before the visible EOD window (~55 trading days for MA50). */
export const MA_LOOKBACK_CALENDAR_DAYS = 80;

export interface ChartCandlePoint<T extends string | number = string | number> {
  time: T;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface ChartVolumePoint<T extends string | number = string | number> {
  time: T;
  value: number;
  color: string;
}

export interface ChartLinePoint<T extends string | number = string | number> {
  time: T;
  value: number;
}

export interface DailyPriceBarInput {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  adj_close?: number;
  volume: number;
}

export interface IntradayMinuteBarInput {
  minute_ts: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

const ICT_DATE_FMT = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Ho_Chi_Minh",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

const ICT_TIME_FMT = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Ho_Chi_Minh",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

function formatUtcIsoDate(date: Date): string {
  const y = date.getUTCFullYear();
  const m = String(date.getUTCMonth() + 1).padStart(2, "0");
  const d = String(date.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function parseIsoDateToUtc(isoDate: string): Date {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate.trim());
  if (!match) {
    throw new Error(`Invalid ISO date: ${isoDate}`);
  }
  return new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
}

function subtractMonthsUtc(base: Date, months: number): Date {
  const year = base.getUTCFullYear();
  const month = base.getUTCMonth();
  const day = base.getUTCDate();
  const target = new Date(Date.UTC(year, month - months, 1));
  const daysInTargetMonth = new Date(
    Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0),
  ).getUTCDate();
  target.setUTCDate(Math.min(day, daysInTargetMonth));
  return target;
}

function subtractDaysUtc(base: Date, days: number): Date {
  const next = new Date(base.getTime());
  next.setUTCDate(next.getUTCDate() - days);
  return next;
}

function todayIctIsoDate(now: Date): string {
  return ICT_DATE_FMT.format(now);
}

/**
 * Compute `end`, `visibleStart`, and `fetchStart` (`YYYY-MM-DD`) for an EOD timeframe.
 * `fetchStart` is shifted back by `MA_LOOKBACK_CALENDAR_DAYS` (80 days) so MA10/MA20/MA50
 * are populated from the very left edge of the visible window.
 */
export function computeEodDateRange(
  timeframe: EodTimeframe,
  referenceDate?: Date | string,
): { fetchStart: string; visibleStart: string; end: string } {
  const endIso =
    typeof referenceDate === "string"
      ? referenceDate.trim()
      : todayIctIsoDate(referenceDate ?? new Date());
  const endUtc = parseIsoDateToUtc(endIso);

  const monthsBack =
    timeframe === "1m"
      ? 1
      : timeframe === "3m"
        ? 3
        : timeframe === "6m"
          ? 6
          : timeframe === "1y"
            ? 12
            : timeframe === "3y"
              ? 36
              : 60;

  const visibleStartUtc = subtractMonthsUtc(endUtc, monthsBack);
  const fetchStartUtc = subtractDaysUtc(visibleStartUtc, MA_LOOKBACK_CALENDAR_DAYS);

  return {
    fetchStart: formatUtcIsoDate(fetchStartUtc),
    visibleStart: formatUtcIsoDate(visibleStartUtc),
    end: formatUtcIsoDate(endUtc),
  };
}

/**
 * Pure O(n) simple moving average over a bar sequence's `close` values.
 * Returns `[]` when `period <= 0` or `bars.length < period`.
 */
export function computeSma<T extends string | number>(
  bars: ReadonlyArray<{ time: T; close: number }>,
  period: number,
): ChartLinePoint<T>[] {
  if (!Number.isInteger(period) || period <= 0 || bars.length < period) {
    return [];
  }

  const out: ChartLinePoint<T>[] = [];
  let sum = 0;
  let validCount = 0;

  for (let i = 0; i < bars.length; i += 1) {
    const close = bars[i].close;
    if (Number.isFinite(close)) {
      sum += close;
      validCount += 1;
    }

    if (i >= period) {
      const dropped = bars[i - period].close;
      if (Number.isFinite(dropped)) {
        sum -= dropped;
        validCount -= 1;
      }
    }

    if (i >= period - 1 && validCount === period) {
      out.push({ time: bars[i].time, value: sum / period });
    }
  }

  return out;
}

function isValidOhlc(open: number, high: number, low: number, close: number): boolean {
  return (
    Number.isFinite(open) &&
    Number.isFinite(high) &&
    Number.isFinite(low) &&
    Number.isFinite(close) &&
    open > 0 &&
    high > 0 &&
    low > 0 &&
    close > 0
  );
}

/**
 * Convert daily `PriceBar[]` into deduplicated, ascending-sorted candlestick and volume
 * histogram series data keyed by ISO date (`YYYY-MM-DD`).
 */
export function mapDailyPriceBars(
  bars: ReadonlyArray<DailyPriceBarInput>,
  colors: { up: string; down: string },
): { candles: ChartCandlePoint<string>[]; volumes: ChartVolumePoint<string>[] } {
  const byDate = new Map<string, ChartCandlePoint<string>>();

  for (const bar of bars) {
    const date = bar.date?.trim();
    const close =
      typeof bar.adj_close === "number" && Number.isFinite(bar.adj_close) && bar.adj_close > 0
        ? bar.adj_close
        : bar.close;
    if (!date || !isValidOhlc(bar.open, bar.high, bar.low, close)) {
      continue;
    }
    const open = bar.open;
    const high = Math.max(open, bar.high, close);
    const low = Math.min(open, bar.low, close);
    const volume = Number.isFinite(bar.volume) && bar.volume > 0 ? bar.volume : 0;
    byDate.set(date, {
      time: date,
      open,
      high,
      low,
      close,
      volume,
    });
  }

  const candles = Array.from(byDate.values()).sort((a, b) =>
    a.time < b.time ? -1 : a.time > b.time ? 1 : 0,
  );
  const volumes = candles.map((c) => ({
    time: c.time,
    value: c.volume,
    color: c.close >= c.open ? colors.up : colors.down,
  }));

  return { candles, volumes };
}

/**
 * Convert intraday `MinuteBar[]` into deduplicated, ascending-sorted candlestick and volume
 * histogram series data keyed by UTC epoch seconds.
 */
export function mapIntradayMinuteBars(
  bars: ReadonlyArray<IntradayMinuteBarInput>,
  colors: { up: string; down: string },
): { candles: ChartCandlePoint<number>[]; volumes: ChartVolumePoint<number>[] } {
  const byTs = new Map<number, ChartCandlePoint<number>>();

  for (const bar of bars) {
    if (!isValidOhlc(bar.open, bar.high, bar.low, bar.close)) {
      continue;
    }
    const ms = Date.parse(bar.minute_ts);
    if (!Number.isFinite(ms)) {
      continue;
    }
    const epochSeconds = Math.floor(ms / 1000);
    const volume = Number.isFinite(bar.volume) && bar.volume > 0 ? bar.volume : 0;
    byTs.set(epochSeconds, {
      time: epochSeconds,
      open: bar.open,
      high: bar.high,
      low: bar.low,
      close: bar.close,
      volume,
    });
  }

  const candles = Array.from(byTs.values()).sort((a, b) => a.time - b.time);
  const volumes = candles.map((c) => ({
    time: c.time,
    value: c.volume,
    color: c.close >= c.open ? colors.up : colors.down,
  }));

  return { candles, volumes };
}

/** Format a UTC epoch-second timestamp as `HH:MM` in ICT (`Asia/Ho_Chi_Minh`, UTC+7). */
export function formatIntradayChartTime(epochSeconds: number): string {
  if (!Number.isFinite(epochSeconds)) {
    return "";
  }
  return ICT_TIME_FMT.format(new Date(epochSeconds * 1000));
}

/**
 * Compute the exact visible `{ from, to }` range for an EOD timeframe while keeping
 * pre-buffered MA lookback candles loaded off the left edge. Returns `null` when
 * there are fewer than 2 visible candles (caller should fall back to `fitContent()`).
 */
export function resolveVisibleEodRange(
  candles: ReadonlyArray<{ time: string }>,
  visibleStart: string,
): { from: string; to: string } | null {
  if (candles.length < 2) {
    return null;
  }
  const to = candles[candles.length - 1].time;
  const firstVisible = candles.find((c) => c.time >= visibleStart);
  if (!firstVisible || firstVisible.time >= to) {
    return null;
  }
  return { from: firstVisible.time, to };
}
