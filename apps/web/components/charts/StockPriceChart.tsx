"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickSeries,
  ColorType,
  createChart,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";

import { fetchPrices } from "@/lib/api";
import { useAppStore } from "@/lib/app-store-context";
import {
  fetchIntradayBars,
  formatCompactShares,
  formatIctTime,
  formatVndPrice,
} from "@/lib/intraday";
import {
  buildSingleSessionCandle,
  computeEodDateRange,
  computeSma,
  EOD_TIMEFRAMES,
  MA_PERIODS,
  mapDailyPriceBars,
  resolveVisibleEodRange,
  type ChartCandlePoint,
  type ChartVolumePoint,
  type IntradayMinuteBarInput,
  type LiveSessionQuoteInput,
  type MaPeriod,
  type PriceChartTimeframe,
} from "@/lib/price-chart";

export interface StockPriceChartProps {
  symbol: string;
  defaultTimeframe?: PriceChartTimeframe;
  allowIntraday?: boolean;
  refPrice?: number;
  liveQuote?: LiveSessionQuoteInput | null;
  height?: number;
  refreshKey?: string | null;
}

interface ChartThemeColors {
  background: string;
  text: string;
  grid: string;
  border: string;
  up: string;
  down: string;
  upVolume: string;
  downVolume: string;
  crosshair: string;
  labelBg: string;
}

interface LegendSnapshot {
  timeLabel: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  ma: Record<MaPeriod, number | null>;
}

const MA_COLORS: Record<MaPeriod, string> = {
  10: "#e0a243",
  20: "#3b82f6",
  50: "#8b5cf6",
};

const REF_LINE_COLOR = "#e0a243";
const DEFAULT_BAR_SPACING = 6;
const SINGLE_CANDLE_BAR_SPACING = 36;
const SINGLE_CANDLE_LOGICAL_RANGE = { from: -6, to: 6 } as const;

function rgbTripletToRgba(raw: string, alpha: number, fallback: string): string {
  const parts = raw.trim().split(/\s+/);
  if (parts.length !== 3) return fallback;
  const nums = parts.map(Number);
  if (nums.some((n) => !Number.isFinite(n))) return fallback;
  return `rgba(${nums[0]}, ${nums[1]}, ${nums[2]}, ${alpha})`;
}

function readChartTheme(): ChartThemeColors {
  if (typeof window === "undefined") {
    return {
      background: "#ffffff",
      text: "#6e6e73",
      grid: "rgba(133, 133, 139, 0.14)",
      border: "rgba(23, 23, 23, 0.12)",
      up: "#16a34a",
      down: "#dc2626",
      upVolume: "rgba(22, 163, 74, 0.35)",
      downVolume: "rgba(220, 38, 38, 0.35)",
      crosshair: "rgba(133, 133, 139, 0.45)",
      labelBg: "#232325",
    };
  }
  const styles = window.getComputedStyle(document.documentElement);
  const bg = styles.getPropertyValue("--bg-surface").trim() || "#ffffff";
  const text = styles.getPropertyValue("--fg-muted").trim() || "#6e6e73";
  const border = styles.getPropertyValue("--border-hairline").trim() || "rgba(133, 133, 139, 0.18)";
  const up = styles.getPropertyValue("--positive").trim() || "#16a34a";
  const down = styles.getPropertyValue("--negative").trim() || "#dc2626";
  const upRgb = styles.getPropertyValue("--positive-rgb").trim();
  const downRgb = styles.getPropertyValue("--negative-rgb").trim();
  const labelBg = styles.getPropertyValue("--bg-raised").trim() || "#232325";

  return {
    background: bg,
    text,
    grid: "rgba(133, 133, 139, 0.14)",
    border,
    up,
    down,
    upVolume: rgbTripletToRgba(upRgb, 0.35, "rgba(22, 163, 74, 0.35)"),
    downVolume: rgbTripletToRgba(downRgb, 0.35, "rgba(220, 38, 38, 0.35)"),
    crosshair: "rgba(133, 133, 139, 0.45)",
    labelBg,
  };
}

function formatLegendTime(
  time: string | number,
  isIntraday: boolean,
  liveTimestamp: string | null,
): string {
  if (isIntraday) {
    const formattedTime = liveTimestamp ? formatIctTime(liveTimestamp) : null;
    if (formattedTime && formattedTime !== "\u2014") {
      return `${String(time)} · ${formattedTime}`;
    }
  }
  return String(time);
}

function toChartTime(time: string | number): Time {
  return (typeof time === "number" ? (time as UTCTimestamp) : time) as Time;
}

function timeKey(time: Time): string | number {
  if (typeof time === "number" || typeof time === "string") {
    return time;
  }
  const month = String(time.month).padStart(2, "0");
  const day = String(time.day).padStart(2, "0");
  return `${time.year}-${month}-${day}`;
}

export function StockPriceChart({
  symbol,
  defaultTimeframe = "3m",
  allowIntraday = false,
  refPrice,
  liveQuote = null,
  height = 400,
  refreshKey = null,
}: StockPriceChartProps) {
  const { dbBackend } = useAppStore();

  const initialTf: PriceChartTimeframe =
    defaultTimeframe === "1d" && !allowIntraday ? "3m" : defaultTimeframe;
  const [timeframe, setTimeframe] = useState<PriceChartTimeframe>(initialTf);
  const [maVisible, setMaVisible] = useState<Record<MaPeriod, boolean>>({
    10: true,
    20: true,
    50: true,
  });

  const [eodCandles, setEodCandles] = useState<ChartCandlePoint<string>[]>([]);
  const [eodVolumes, setEodVolumes] = useState<ChartVolumePoint<string>[]>([]);
  const [intradayBars, setIntradayBars] = useState<IntradayMinuteBarInput[]>([]);
  const [intradayAsOf, setIntradayAsOf] = useState<string | null>(null);
  const [visibleStart, setVisibleStart] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [legend, setLegend] = useState<LegendSnapshot | null>(null);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const maSeriesRef = useRef<Record<MaPeriod, ISeriesApi<"Line"> | null>>({
    10: null,
    20: null,
    50: null,
  });
  const refPriceLineRef = useRef<IPriceLine | null>(null);
  const lastIntradayKeyRef = useRef<string | null>(null);
  const prevIntradaySymbolRef = useRef<string>("");

  const candleMapRef = useRef<Map<string | number, ChartCandlePoint>>(new Map());
  const maMapsRef = useRef<Record<MaPeriod, Map<string | number, number>>>({
    10: new Map(),
    20: new Map(),
    50: new Map(),
  });
  const latestLegendRef = useRef<LegendSnapshot | null>(null);

  // Keep effective timeframe valid if allowIntraday changes
  const effectiveTimeframe: PriceChartTimeframe =
    timeframe === "1d" && !allowIntraday ? "3m" : timeframe;
  const isIntraday = effectiveTimeframe === "1d";

  const liveTimestamp = liveQuote?.updated_at ?? intradayAsOf ?? refreshKey ?? null;
  const isIntradayRef = useRef<boolean>(isIntraday);
  isIntradayRef.current = isIntraday;
  const liveTimestampRef = useRef<string | null>(liveTimestamp);
  liveTimestampRef.current = liveTimestamp;

  const { candles, volumes } = useMemo<{
    candles: ChartCandlePoint[];
    volumes: ChartVolumePoint[];
  }>(() => {
    if (isIntraday) {
      const theme = readChartTheme();
      const volColors = { up: theme.upVolume, down: theme.downVolume };
      return buildSingleSessionCandle(intradayBars, volColors, {
        liveQuote,
        sessionDate: liveTimestamp,
      });
    }
    return { candles: eodCandles, volumes: eodVolumes };
  }, [isIntraday, intradayBars, liveQuote, liveTimestamp, eodCandles, eodVolumes]);

  const timeframes = useMemo<PriceChartTimeframe[]>(
    () => (allowIntraday ? ["1d", ...EOD_TIMEFRAMES] : [...EOD_TIMEFRAMES]),
    [allowIntraday],
  );

  // Data fetching effect
  useEffect(() => {
    const cleanSymbol = symbol.trim().toUpperCase();
    if (!cleanSymbol) {
      setEodCandles([]);
      setEodVolumes([]);
      setIntradayBars([]);
      setIntradayAsOf(null);
      setVisibleStart(null);
      setError(null);
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(null);

    if (effectiveTimeframe === "1d") {
      if (prevIntradaySymbolRef.current !== cleanSymbol) {
        prevIntradaySymbolRef.current = cleanSymbol;
        setIntradayBars([]);
        setIntradayAsOf(null);
      }
      fetchIntradayBars(cleanSymbol, controller.signal)
        .then((res) => {
          setIntradayBars(res.bars ?? []);
          setIntradayAsOf(res.as_of ?? null);
          setVisibleStart(null);
        })
        .catch((err: unknown) => {
          if (controller.signal.aborted) return;
          setError(err instanceof Error ? err.message : "Failed to load intraday bars");
          setIntradayBars([]);
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoading(false);
        });
    } else {
      const theme = readChartTheme();
      const volColors = { up: theme.upVolume, down: theme.downVolume };
      const range = computeEodDateRange(effectiveTimeframe);
      fetchPrices(
        cleanSymbol,
        { start: range.fetchStart, end: range.end },
        controller.signal,
      )
        .then((res) => {
          const mapped = mapDailyPriceBars(res.rows ?? [], volColors);
          setEodCandles(mapped.candles);
          setEodVolumes(mapped.volumes);
          setVisibleStart(range.visibleStart);
        })
        .catch((err: unknown) => {
          if (controller.signal.aborted) return;
          setError(err instanceof Error ? err.message : "Failed to load price history");
          setEodCandles([]);
          setEodVolumes([]);
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoading(false);
        });
    }

    return () => controller.abort();
  }, [symbol, effectiveTimeframe, dbBackend, refreshKey]);

  // Mount & clean up the lightweight-charts instance (StrictMode safe)
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const theme = readChartTheme();
    const chart = createChart(el, {
      width: el.clientWidth || 640,
      height,
      layout: {
        background: { type: ColorType.Solid, color: theme.background },
        textColor: theme.text,
        fontFamily: "var(--font-mono), ui-monospace, SFMono-Regular, monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: theme.grid },
        horzLines: { color: theme.grid },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: {
          color: theme.crosshair,
          labelBackgroundColor: theme.labelBg,
        },
        horzLine: {
          color: theme.crosshair,
          labelBackgroundColor: theme.labelBg,
        },
      },
      rightPriceScale: {
        borderColor: theme.border,
        scaleMargins: { top: 0.08, bottom: 0.24 },
      },
      timeScale: {
        borderColor: theme.border,
        timeVisible: false,
        secondsVisible: false,
      },
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: theme.up,
      downColor: theme.down,
      borderVisible: false,
      wickUpColor: theme.up,
      wickDownColor: theme.down,
      priceFormat: {
        type: "price",
        precision: 0,
        minMove: 1,
      },
    });

    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceScaleId: "",
      priceFormat: { type: "volume" },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.78, bottom: 0 },
    });

    const ma10Series = chart.addSeries(LineSeries, {
      color: MA_COLORS[10],
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: false,
    });
    const ma20Series = chart.addSeries(LineSeries, {
      color: MA_COLORS[20],
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: false,
    });
    const ma50Series = chart.addSeries(LineSeries, {
      color: MA_COLORS[50],
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: false,
    });

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    volumeSeriesRef.current = volumeSeries;
    maSeriesRef.current = { 10: ma10Series, 20: ma20Series, 50: ma50Series };
    refPriceLineRef.current = null;

    const handleCrosshairMove = (param: { time?: Time }) => {
      if (!param.time) {
        setLegend(latestLegendRef.current);
        return;
      }
      const key = timeKey(param.time);
      const bar = candleMapRef.current.get(key);
      if (!bar) {
        setLegend(latestLegendRef.current);
        return;
      }
      setLegend({
        timeLabel: formatLegendTime(
          bar.time,
          isIntradayRef.current,
          liveTimestampRef.current,
        ),
        open: bar.open,
        high: bar.high,
        low: bar.low,
        close: bar.close,
        volume: bar.volume,
        ma: {
          10: maMapsRef.current[10].get(key) ?? null,
          20: maMapsRef.current[20].get(key) ?? null,
          50: maMapsRef.current[50].get(key) ?? null,
        },
      });
    };

    chart.subscribeCrosshairMove(handleCrosshairMove);

    const applyTheme = () => {
      const next = readChartTheme();
      chart.applyOptions({
        layout: {
          background: { type: ColorType.Solid, color: next.background },
          textColor: next.text,
        },
        grid: {
          vertLines: { color: next.grid },
          horzLines: { color: next.grid },
        },
        rightPriceScale: { borderColor: next.border },
        timeScale: { borderColor: next.border },
        crosshair: {
          vertLine: { color: next.crosshair, labelBackgroundColor: next.labelBg },
          horzLine: { color: next.crosshair, labelBackgroundColor: next.labelBg },
        },
      });
      candleSeries.applyOptions({
        upColor: next.up,
        downColor: next.down,
        wickUpColor: next.up,
        wickDownColor: next.down,
      });
    };

    const resizeObserver = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width;
      if (width && width > 0) {
        chart.applyOptions({ width: Math.floor(width) });
      }
    });
    resizeObserver.observe(el);

    const mutationObserver = new MutationObserver(applyTheme);
    mutationObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class", "data-theme", "style"],
    });

    const colorSchemeQuery = window.matchMedia("(prefers-color-scheme: dark)");
    colorSchemeQuery.addEventListener("change", applyTheme);

    return () => {
      colorSchemeQuery.removeEventListener("change", applyTheme);
      mutationObserver.disconnect();
      resizeObserver.disconnect();
      chart.unsubscribeCrosshairMove(handleCrosshairMove);
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
      maSeriesRef.current = { 10: null, 20: null, 50: null };
      refPriceLineRef.current = null;
      lastIntradayKeyRef.current = null;
    };
  }, [height]);

  // Push series data, time formatting, MA lines, and visible range
  useEffect(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    const volumeSeries = volumeSeriesRef.current;
    if (!chart || !candleSeries || !volumeSeries) return;

    const theme = readChartTheme();
    const nextCandleMap = new Map<string | number, ChartCandlePoint>();
    for (const c of candles) {
      nextCandleMap.set(c.time, c);
    }
    candleMapRef.current = nextCandleMap;

    const nextMaMaps: Record<MaPeriod, Map<string | number, number>> = {
      10: new Map(),
      20: new Map(),
      50: new Map(),
    };

    if (isIntraday) {
      for (const period of MA_PERIODS) {
        const maSeries = maSeriesRef.current[period];
        if (maSeries) {
          maSeries.setData([]);
          maSeries.applyOptions({ visible: false });
        }
      }
      maMapsRef.current = nextMaMaps;

      if (candles.length === 1 && volumes.length === 1) {
        const single = candles[0];
        const singleVol = volumes[0];
        const nextKey = `${symbol.trim().toUpperCase()}:${String(single.time)}`;
        const candlePoint = {
          time: toChartTime(single.time),
          open: single.open,
          high: single.high,
          low: single.low,
          close: single.close,
        };
        const volumePoint = {
          time: toChartTime(singleVol.time),
          value: singleVol.value,
          color: single.close >= single.open ? theme.upVolume : theme.downVolume,
        };

        if (lastIntradayKeyRef.current === nextKey) {
          candleSeries.update(candlePoint);
          volumeSeries.update(volumePoint);
        } else {
          chart.applyOptions({
            localization: { timeFormatter: undefined },
            timeScale: {
              timeVisible: false,
              secondsVisible: false,
              tickMarkFormatter: undefined,
              barSpacing: SINGLE_CANDLE_BAR_SPACING,
            },
          });
          candleSeries.setData([candlePoint]);
          volumeSeries.setData([volumePoint]);
          chart.timeScale().setVisibleLogicalRange(SINGLE_CANDLE_LOGICAL_RANGE);
          lastIntradayKeyRef.current = nextKey;
        }
      } else {
        lastIntradayKeyRef.current = null;
        candleSeries.setData([]);
        volumeSeries.setData([]);
      }
    } else {
      lastIntradayKeyRef.current = null;
      chart.applyOptions({
        localization: { timeFormatter: undefined },
        timeScale: {
          timeVisible: false,
          secondsVisible: false,
          tickMarkFormatter: undefined,
          barSpacing: DEFAULT_BAR_SPACING,
        },
      });

      candleSeries.setData(
        candles.map((c) => ({
          time: toChartTime(c.time),
          open: c.open,
          high: c.high,
          low: c.low,
          close: c.close,
        })),
      );
      volumeSeries.setData(
        volumes.map((v, idx) => {
          const bar = candles[idx];
          return {
            time: toChartTime(v.time),
            value: v.value,
            color: bar && bar.close >= bar.open ? theme.upVolume : theme.downVolume,
          };
        }),
      );

      for (const period of MA_PERIODS) {
        const maSeries = maSeriesRef.current[period];
        const hasEnough = candles.length >= period;
        const shouldShow = hasEnough && maVisible[period];
        const smaData = shouldShow ? computeSma(candles, period) : [];
        for (const pt of smaData) {
          nextMaMaps[period].set(pt.time, pt.value);
        }
        if (maSeries) {
          maSeries.setData(
            smaData.map((pt) => ({ time: toChartTime(pt.time), value: pt.value })),
          );
          maSeries.applyOptions({ visible: shouldShow });
        }
      }
      maMapsRef.current = nextMaMaps;

      if (candles.length > 0) {
        if (visibleStart) {
          const stringCandles = candles.filter(
            (c): c is ChartCandlePoint<string> => typeof c.time === "string",
          );
          const visibleRange = resolveVisibleEodRange(stringCandles, visibleStart);
          if (visibleRange) {
            const ts = chart.timeScale();
            ts.setVisibleRange({
              from: visibleRange.from as Time,
              to: visibleRange.to as Time,
            });
            ts.scrollToPosition(0, false);
          } else {
            chart.timeScale().fitContent();
          }
        } else {
          chart.timeScale().fitContent();
        }
      }
    }

    if (candles.length > 0) {
      const last = candles[candles.length - 1];
      const snapshot: LegendSnapshot = {
        timeLabel: formatLegendTime(last.time, isIntraday, liveTimestamp),
        open: last.open,
        high: last.high,
        low: last.low,
        close: last.close,
        volume: last.volume,
        ma: {
          10: nextMaMaps[10].get(last.time) ?? null,
          20: nextMaMaps[20].get(last.time) ?? null,
          50: nextMaMaps[50].get(last.time) ?? null,
        },
      };
      latestLegendRef.current = snapshot;
      setLegend(snapshot);
    } else {
      latestLegendRef.current = null;
      setLegend(null);
    }
  }, [candles, volumes, isIntraday, maVisible, visibleStart, symbol, liveTimestamp]);

  // Manage optional dashed reference price line for intraday 1d
  useEffect(() => {
    const candleSeries = candleSeriesRef.current;
    if (!candleSeries) return;

    if (refPriceLineRef.current) {
      candleSeries.removePriceLine(refPriceLineRef.current);
      refPriceLineRef.current = null;
    }

    if (isIntraday && refPrice && Number.isFinite(refPrice) && refPrice > 0) {
      refPriceLineRef.current = candleSeries.createPriceLine({
        price: refPrice,
        color: REF_LINE_COLOR,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: "Ref",
      });
    }
  }, [isIntraday, refPrice, candles.length]);

  const toggleMa = (period: MaPeriod) => {
    setMaVisible((prev) => ({ ...prev, [period]: !prev[period] }));
  };

  return (
    <div className="space-y-2.5">
      {/* Top bar: OHLCV + MA legend and MA toggle pills */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] tabular-nums text-fg-secondary">
          <span className="font-semibold text-fg">{symbol.toUpperCase()}</span>
          {legend ? (
            <>
              <span className="text-fg-muted">{legend.timeLabel}</span>
              <span>
                O <span className="text-fg">{formatVndPrice(legend.open)}</span>
              </span>
              <span>
                H <span className="text-fg">{formatVndPrice(legend.high)}</span>
              </span>
              <span>
                L <span className="text-fg">{formatVndPrice(legend.low)}</span>
              </span>
              <span>
                C{" "}
                <span className={legend.close >= legend.open ? "text-positive" : "text-negative"}>
                  {formatVndPrice(legend.close)}
                </span>
              </span>
              <span>
                Vol <span className="text-fg">{formatCompactShares(legend.volume)}</span>
              </span>
              {MA_PERIODS.map((period) => {
                const value = legend.ma[period];
                if (value === null || !maVisible[period]) return null;
                return (
                  <span key={period} style={{ color: MA_COLORS[period] }}>
                    MA{period} {formatVndPrice(value)}
                  </span>
                );
              })}
            </>
          ) : (
            <span className="text-fg-muted">
              {loading ? "Loading..." : error ? "Unavailable" : "No bars"}
            </span>
          )}
        </div>

        <div className="inline-flex items-center gap-1" role="group" aria-label="Moving averages">
          {MA_PERIODS.map((period) => {
            const disabled = candles.length < period;
            const active = maVisible[period] && !disabled;
            return (
              <button
                key={period}
                type="button"
                disabled={disabled}
                aria-pressed={active}
                onClick={() => toggleMa(period)}
                className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-40 ${
                  active
                    ? "border-strong bg-raised text-fg"
                    : "border-hairline bg-transparent text-fg-muted hover:text-fg"
                }`}
              >
                <span
                  aria-hidden="true"
                  className="mr-1 inline-block h-1.5 w-1.5 rounded-full"
                  style={{ backgroundColor: MA_COLORS[period] }}
                />
                MA{period}
              </button>
            );
          })}
        </div>
      </div>

      {/* Chart canvas container */}
      <div className="relative overflow-hidden rounded-lg border border-hairline" style={{ height }}>
        <div
          ref={containerRef}
          className="h-full w-full"
          role="img"
          aria-label={`${symbol.toUpperCase()} ${effectiveTimeframe.toUpperCase()} candlestick price and volume chart`}
        />

        {error && (!isIntraday || candles.length === 0) && (
          <div className="absolute inset-0 flex items-center justify-center bg-surface/90 px-4 text-center text-xs text-negative">
            {error}
          </div>
        )}

        {!error && loading && candles.length === 0 && (
          <div className="absolute inset-0 flex items-center justify-center bg-surface/75 text-xs text-fg-muted">
            Loading {effectiveTimeframe === "1d" ? "live session candle" : "price history"}...
          </div>
        )}

        {!error && !loading && candles.length === 0 && (
          <div className="absolute inset-0 flex items-center justify-center bg-surface/85 px-4 text-center text-xs text-fg-muted">
            {effectiveTimeframe === "1d"
              ? "No live session data available yet."
              : `No price history available for ${symbol.toUpperCase()}.`}
          </div>
        )}
      </div>

      {/* Bottom timeframe pill bar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          role="group"
          aria-label="Price chart timeframe"
          className="inline-flex flex-wrap items-center gap-0.5 rounded-full border border-hairline bg-raised/70 p-0.5"
        >
          {timeframes.map((tf) => {
            const active = tf === effectiveTimeframe;
            return (
              <button
                key={tf}
                type="button"
                aria-pressed={active}
                onClick={() => setTimeframe(tf)}
                className={`min-h-[26px] rounded-full px-2.5 font-mono text-[11px] font-medium uppercase transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                  active
                    ? "border border-hairline bg-surface text-fg shadow-sm"
                    : "border border-transparent text-fg-secondary hover:text-fg"
                }`}
              >
                {tf}
              </button>
            );
          })}
        </div>

        <span className="font-mono text-[10px] tabular-nums text-fg-muted">
          {isIntraday
            ? "Live 1D · ICT"
            : `${candles.length} ${candles.length === 1 ? "bar" : "bars"} · VND`}
        </span>
      </div>
    </div>
  );
}
