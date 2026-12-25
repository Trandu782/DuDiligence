"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { TooltipBox } from "@/components/charts/TooltipBox";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import {
  selectClass,
  tableBodyCellClass,
  tableHeaderCellClass,
  tableHeaderRowClass,
  tableRowHoverClass,
} from "@/components/ui/Field";
import { ChevronDownIcon, ChevronUpIcon, XIcon } from "@/components/ui/Icons";
import {
  compareUniverseStocks,
  fetchPriceRanges,
  formatBenchmarkLabel,
  type BenchmarkOption,
  type PriceRangeResponse,
  type UniverseCompareResponse,
} from "@/lib/api";
import { useAppStore } from "@/lib/app-store-context";
import {
  AXIS_TEXT,
  AXIS_TICK,
  CHART_COLORS,
  GRID_STROKE,
  formatAxisPercent,
  formatDateTick,
  formatDayMonthTick,
  formatPercent,
  formatSignedPercent,
} from "@/lib/chart-theme";
import {
  DEFAULT_VISIBLE_STOCKS,
  growthToNormalizedPctPoints,
  initialHiddenStockSeries,
  sortComparisonStocks,
  stockSeriesColor,
  type CompareSortKey,
} from "@/lib/stock-compare";

import { PriceRangeTable } from "./PriceRangeTable";
import {
  TIMEFRAME_PRESETS,
  resolveTimeframe,
  todayIso,
  type TimeframeSelection,
} from "@/lib/timeframe";

const BENCHMARK_COLOR = CHART_COLORS.benchmark;
const EQUAL_WEIGHT_COLOR = CHART_COLORS.capitalLine;
const MAX_COMPARE_SYMBOLS = 50;
const SHORT_WINDOW_DAYS = 92;
const COMPARE_PRESETS = TIMEFRAME_PRESETS.filter((preset) => preset !== "Custom");

type ChartRow = Record<string, string | number>;

interface TooltipEntry {
  dataKey?: string | number;
  name?: string | number;
  value?: number | string | Array<number | string>;
  color?: string;
}

function ChartTooltip({
  active,
  label,
  payload,
}: {
  active?: boolean;
  label?: string | number;
  payload?: TooltipEntry[];
}) {
  if (!active || !payload || payload.length === 0) return null;
  const rows = payload.filter(
    (entry) => typeof entry.value === "number" && Number.isFinite(entry.value),
  );
  if (rows.length === 0) return null;
  return (
    <TooltipBox>
      <p className="font-mono font-medium text-fg">{String(label ?? "")}</p>
      <ul className="mt-1.5 space-y-1">
        {rows.map((entry) => (
          <li key={String(entry.dataKey ?? entry.name)} className="flex items-center gap-3">
            <span className="flex items-center gap-1.5 text-fg-secondary">
              <span
                className="inline-block h-2 w-2 rounded-full"
                style={{ backgroundColor: entry.color ?? BENCHMARK_COLOR }}
                aria-hidden="true"
              />
              {String(entry.name ?? "")}
            </span>
            <span className="ml-auto font-mono tabular-nums text-fg">
              {formatSignedPercent((entry.value as number) / 100)}
            </span>
          </li>
        ))}
      </ul>
    </TooltipBox>
  );
}

const TABLE_COLUMNS: ReadonlyArray<{
  key: CompareSortKey;
  label: string;
  align: "left" | "right";
}> = [
  { key: "symbol", label: "Ticker", align: "left" },
  { key: "total_return", label: "Total return", align: "right" },
  { key: "excess_return", label: "vs Benchmark", align: "right" },
  { key: "annualized_return", label: "Annualized", align: "right" },
  { key: "volatility", label: "Volatility", align: "right" },
  { key: "max_drawdown", label: "Max drawdown", align: "right" },
  { key: "beta", label: "Beta", align: "right" },
];

export function StockBenchmarkPanel({
  selected,
  benchmark,
  benchmarks,
  timeframe,
  latestDate,
  windowError,
  onBenchmarkChange,
  onTimeframeChange,
  onRemoveSymbol,
  onOpenDetail,
}: {
  selected: string[];
  benchmark: string;
  benchmarks: BenchmarkOption[];
  timeframe: TimeframeSelection;
  latestDate: string | null;
  windowError: string | null;
  onBenchmarkChange: (code: string) => void;
  onTimeframeChange: (next: TimeframeSelection) => void;
  onRemoveSymbol: (code: string) => void;
  onOpenDetail: (code: string) => void;
}) {
  const { dbBackend } = useAppStore();
  const [expanded, setExpanded] = useState(false);
  const [data, setData] = useState<UniverseCompareResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [rangeData, setRangeData] = useState<PriceRangeResponse | null>(null);
  const [rangeLoading, setRangeLoading] = useState(false);
  const [rangeError, setRangeError] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Record<string, boolean>>({});
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [sortBy, setSortBy] = useState<CompareSortKey>("excess_return");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  const activeBenchmark = benchmark || benchmarks[0]?.code || "VNINDEX";
  const resolved = useMemo(
    () => resolveTimeframe(timeframe, latestDate ?? todayIso()),
    [timeframe, latestDate],
  );

  const symbolsToCompare = useMemo(
    () => selected.slice(0, MAX_COMPARE_SYMBOLS),
    [selected],
  );
  const symbolsKey = symbolsToCompare.join(",");

  useEffect(() => {
    if (!expanded) {
      return;
    }
    if (symbolsToCompare.length === 0 || windowError !== null) {
      setData(null);
      setFetchError(null);
      setLoading(false);
      return;
    }

    let active = true;
    const controller = new AbortController();
    setLoading(true);
    setFetchError(null);

    const timer = setTimeout(() => {
      compareUniverseStocks(
        {
          symbols: symbolsToCompare,
          start: resolved.start,
          end: resolved.end,
          benchmark: activeBenchmark,
        },
        controller.signal,
      )
        .then((response) => {
          if (!active || controller.signal.aborted) return;
          setData(response);
          setFetchError(null);
        })
        .catch((err: unknown) => {
          if (!active || controller.signal.aborted) return;
          if (err instanceof Error && err.name === "AbortError") return;
          setFetchError(err instanceof Error ? err.message : "Failed to compare stocks.");
        })
        .finally(() => {
          if (active && !controller.signal.aborted) {
            setLoading(false);
          }
        });
    }, 300);

    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [
    expanded,
    symbolsKey,
    symbolsToCompare,
    resolved.start,
    resolved.end,
    activeBenchmark,
    windowError,
    dbBackend,
  ]);

  useEffect(() => {
    if (!expanded) {
      return;
    }
    if (symbolsToCompare.length === 0) {
      setRangeData(null);
      setRangeError(null);
      setRangeLoading(false);
      return;
    }

    let active = true;
    const controller = new AbortController();
    setRangeLoading(true);
    setRangeError(null);

    const timer = setTimeout(() => {
      fetchPriceRanges(symbolsToCompare, controller.signal)
        .then((response) => {
          if (!active || controller.signal.aborted) return;
          setRangeData(response);
          setRangeError(null);
        })
        .catch((err: unknown) => {
          if (!active || controller.signal.aborted) return;
          if (err instanceof Error && err.name === "AbortError") return;
          setRangeError(
            err instanceof Error ? err.message : "Failed to load price ranges.",
          );
        })
        .finally(() => {
          if (active && !controller.signal.aborted) {
            setRangeLoading(false);
          }
        });
    }, 300);

    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [expanded, symbolsKey, symbolsToCompare, dbBackend]);

  const keptSymbols = useMemo(
    () => (data ? data.stocks.map((stock) => stock.symbol) : []),
    [data],
  );
  const keptSymbolsKey = keptSymbols.join(",");

  useEffect(() => {
    setHidden(initialHiddenStockSeries(keptSymbols, DEFAULT_VISIBLE_STOCKS));
  }, [keptSymbolsKey, keptSymbols]);

  const chartRows = useMemo(() => {
    if (!data) return [];
    const byDate = new Map<string, ChartRow>();
    const ensure = (date: string): ChartRow => {
      const existing = byDate.get(date);
      if (existing) return existing;
      const row: ChartRow = { date };
      byDate.set(date, row);
      return row;
    };

    for (const point of growthToNormalizedPctPoints(
      data.benchmark.dates,
      data.benchmark.growth,
    )) {
      ensure(point.date).benchmark = point.value;
    }
    for (const point of growthToNormalizedPctPoints(
      data.equal_weight.dates,
      data.equal_weight.growth,
    )) {
      ensure(point.date).equal_weight = point.value;
    }
    for (const stock of data.stocks) {
      for (const point of growthToNormalizedPctPoints(stock.dates, stock.growth)) {
        ensure(point.date)[stock.symbol] = point.value;
      }
    }

    return [...byDate.values()].sort((a, b) =>
      String(a.date).localeCompare(String(b.date)),
    );
  }, [data]);

  const isShortWindow = useMemo(() => {
    if (chartRows.length < 2) return false;
    const first = Date.parse(String(chartRows[0]!.date));
    const last = Date.parse(String(chartRows[chartRows.length - 1]!.date));
    if (!Number.isFinite(first) || !Number.isFinite(last)) return false;
    return (last - first) / (1000 * 60 * 60 * 24) <= SHORT_WINDOW_DAYS;
  }, [chartRows]);

  const sortedStocks = useMemo(
    () => (data ? sortComparisonStocks(data.stocks, sortBy, sortDir) : []),
    [data, sortBy, sortDir],
  );

  function handleSort(key: CompareSortKey) {
    if (sortBy === key) {
      setSortDir((current) => (current === "desc" ? "asc" : "desc"));
    } else {
      setSortBy(key);
      setSortDir(key === "symbol" ? "asc" : "desc");
    }
  }

  function handleShowTop8() {
    setHidden(initialHiddenStockSeries(keptSymbols, DEFAULT_VISIBLE_STOCKS));
  }

  function handleShowAll() {
    setHidden({});
  }

  function handleOnlyBenchmark() {
    const next: Record<string, boolean> = { equal_weight: true };
    for (const sym of keptSymbols) {
      next[sym] = true;
    }
    setHidden(next);
  }

  function toggleSeries(id: string) {
    setHidden((current) => ({ ...current, [id]: !(current[id] ?? false) }));
  }

  const benchmarkChoices =
    benchmarks.length > 0
      ? benchmarks
      : [{ code: activeBenchmark, name: activeBenchmark, exchange: "" }];

  const warnings = data?.warnings ?? [];
  const nonDropWarnings = data
    ? warnings.filter(
        (warning) => !data.dropped.some((item) => warning.startsWith(`${item.code} dropped:`)),
      )
    : [];

  const legendItems = data
    ? [
        { id: "benchmark", label: data.benchmark.code, color: BENCHMARK_COLOR },
        { id: "equal_weight", label: "Equal-weight basket", color: EQUAL_WEIGHT_COLOR },
        ...data.stocks.map((stock, index) => ({
          id: stock.symbol,
          label: stock.symbol,
          color: stockSeriesColor(index),
        })),
      ]
    : [];

  return (
    <div className="mt-4 rounded-lg border border-hairline bg-surface">
      <button
        type="button"
        onClick={() => setExpanded((current) => !current)}
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left transition-colors duration-150 ease-unslop hover:bg-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium text-fg">
            Track selected stocks vs benchmark
          </span>
          <span className="font-mono text-xs text-fg-muted">
            {activeBenchmark} · {timeframe.preset}
            {selected.length > 0 ? ` · ${selected.length} selected` : ""}
          </span>
        </div>
        {expanded ? (
          <ChevronUpIcon size={16} className="shrink-0 text-fg-muted" />
        ) : (
          <ChevronDownIcon size={16} className="shrink-0 text-fg-muted" />
        )}
      </button>

      {expanded && (
        <div className="space-y-4 border-t border-hairline p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <label
                htmlFor="step1-compare-benchmark"
                className="text-xs font-medium text-fg-secondary"
              >
                Benchmark
              </label>
              <select
                id="step1-compare-benchmark"
                value={activeBenchmark}
                onChange={(event) => onBenchmarkChange(event.target.value)}
                className={`${selectClass} h-8 py-1 text-xs`}
              >
                {benchmarkChoices.map((option) => (
                  <option key={option.code} value={option.code}>
                    {option.name && option.name !== option.code
                      ? `${option.code} \u2014 ${formatBenchmarkLabel(option)}`
                      : formatBenchmarkLabel(option)}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {COMPARE_PRESETS.map((preset) => {
                const active = timeframe.preset === preset;
                return (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => onTimeframeChange({ ...timeframe, preset })}
                    aria-pressed={active}
                    className={`rounded-md border px-2.5 py-1 font-mono text-xs transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                      active
                        ? "border-accent bg-accent-subtle font-medium text-accent-ink"
                        : "border-hairline bg-surface text-fg-secondary hover:border-strong hover:text-fg"
                    }`}
                  >
                    {preset}
                  </button>
                );
              })}
              {timeframe.preset === "Custom" && (
                <Badge tone="accent">
                  Custom ({resolved.start} – {resolved.end})
                </Badge>
              )}
            </div>
          </div>

          {selected.length > MAX_COMPARE_SYMBOLS && (
            <p className="text-xs text-fg-muted">
              Comparing the first {MAX_COMPARE_SYMBOLS} of {selected.length} selected tickers.
            </p>
          )}

          {selected.length === 0 ? (
            <p className="text-xs text-fg-muted">
              Add at least one stock above to compare against the benchmark.
            </p>
          ) : windowError ? (
            <p className="rounded-md border border-warn-border bg-warn-subtle px-3 py-2 text-xs text-warn">
              {windowError}
            </p>
          ) : fetchError ? (
            <p className="rounded-md border border-negative/30 bg-negative/10 px-3 py-2 text-xs text-negative">
              {fetchError}
            </p>
          ) : loading && !data ? (
            <p className="text-xs text-fg-muted">Loading V2 comparison…</p>
          ) : data ? (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs text-fg-muted">
                  Cumulative return from start (
                  <span className="font-mono tabular-nums">
                    {data.start} to {data.end}
                  </span>
                  ){loading ? " · updating…" : ""}
                </p>
                <div className="flex flex-wrap items-center gap-1.5">
                  {data.stocks.length > DEFAULT_VISIBLE_STOCKS && (
                    <Button size="sm" variant="ghost" onClick={handleShowTop8}>
                      Top {DEFAULT_VISIBLE_STOCKS}
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={handleShowAll}>
                    Show all
                  </Button>
                  <Button size="sm" variant="ghost" onClick={handleOnlyBenchmark}>
                    Only benchmark
                  </Button>
                </div>
              </div>

              <div
                className="flex flex-wrap gap-1.5 text-xs"
                role="group"
                aria-label="Toggle comparison series"
              >
                {legendItems.map((item) => {
                  const off = hidden[item.id] ?? false;
                  const isHovered = hoveredId === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => toggleSeries(item.id)}
                      onMouseEnter={() => setHoveredId(item.id)}
                      onMouseLeave={() => setHoveredId(null)}
                      aria-pressed={!off}
                      className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                        off
                          ? "border-hairline bg-surface text-fg-muted line-through"
                          : isHovered
                            ? "border-strong bg-raised font-medium text-fg"
                            : "border-hairline bg-surface text-fg-secondary hover:border-strong hover:text-fg"
                      }`}
                    >
                      <span
                        className="inline-block h-2 w-2 rounded-full"
                        style={{ backgroundColor: off ? "#85858b" : item.color }}
                        aria-hidden="true"
                      />
                      {item.label}
                    </button>
                  );
                })}
              </div>

              <div role="img" aria-label="Selected stocks cumulative return versus benchmark.">
                <ResponsiveContainer width="100%" height={280}>
                  <LineChart
                    data={chartRows}
                    margin={{ top: 8, right: 16, bottom: 4, left: 4 }}
                  >
                    <CartesianGrid stroke={GRID_STROKE} strokeDasharray="3 3" />
                    <XAxis
                      dataKey="date"
                      tick={AXIS_TICK}
                      tickFormatter={isShortWindow ? formatDayMonthTick : formatDateTick}
                      minTickGap={48}
                      tickMargin={6}
                    />
                    <YAxis
                      tick={AXIS_TICK}
                      width={56}
                      tickFormatter={(value: number) => formatAxisPercent(value / 100)}
                      label={{
                        value: "Change from start",
                        angle: -90,
                        position: "insideLeft",
                        fill: AXIS_TEXT,
                        fontSize: 11,
                      }}
                    />
                    <Tooltip
                      content={<ChartTooltip />}
                      cursor={{ stroke: GRID_STROKE, strokeDasharray: "3 3" }}
                    />
                    <ReferenceLine y={0} stroke={GRID_STROKE} strokeDasharray="4 4" />
                    <Line
                      type="monotone"
                      dataKey="benchmark"
                      name={data.benchmark.code}
                      stroke={BENCHMARK_COLOR}
                      strokeWidth={hoveredId === "benchmark" ? 2.8 : 2.2}
                      strokeOpacity={hoveredId === null || hoveredId === "benchmark" ? 1 : 0.25}
                      strokeDasharray="6 4"
                      dot={false}
                      connectNulls
                      isAnimationActive={false}
                      hide={hidden.benchmark ?? false}
                    />
                    <Line
                      type="monotone"
                      dataKey="equal_weight"
                      name="Equal-weight basket"
                      stroke={EQUAL_WEIGHT_COLOR}
                      strokeWidth={hoveredId === "equal_weight" ? 2.6 : 1.8}
                      strokeOpacity={
                        hoveredId === null || hoveredId === "equal_weight" ? 0.9 : 0.2
                      }
                      dot={false}
                      connectNulls
                      isAnimationActive={false}
                      hide={hidden.equal_weight ?? false}
                    />
                    {data.stocks.map((stock, index) => {
                      const active = hoveredId === null || hoveredId === stock.symbol;
                      return (
                        <Line
                          key={stock.symbol}
                          type="monotone"
                          dataKey={stock.symbol}
                          name={stock.symbol}
                          stroke={stockSeriesColor(index)}
                          strokeWidth={hoveredId === stock.symbol ? 2.4 : 1.5}
                          strokeOpacity={active ? 1 : 0.2}
                          dot={false}
                          connectNulls
                          isAnimationActive={false}
                          hide={hidden[stock.symbol] ?? false}
                        />
                      );
                    })}
                  </LineChart>
                </ResponsiveContainer>
              </div>

              <div className="overflow-x-auto rounded-lg border border-hairline">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className={tableHeaderRowClass}>
                      {TABLE_COLUMNS.map((col) => {
                        const isSorted = sortBy === col.key;
                        return (
                          <th
                            key={col.key}
                            className={`${tableHeaderCellClass} ${
                              col.key === "symbol" ? "sticky left-0 z-10 bg-surface" : ""
                            } ${col.align === "right" ? "text-right" : "text-left"}`}
                          >
                            <button
                              type="button"
                              onClick={() => handleSort(col.key)}
                              className="inline-flex items-center gap-1 font-medium text-fg-secondary hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                            >
                              <span>{col.label}</span>
                              {isSorted ? (
                                <span aria-hidden="true">
                                  {sortDir === "desc" ? "↓" : "↑"}
                                </span>
                              ) : null}
                            </button>
                          </th>
                        );
                      })}
                      <th className={`${tableHeaderCellClass} text-right`}>Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hairline">
                    {sortedStocks.map((stock) => {
                      const excessClass =
                        stock.excess_return > 0
                          ? "text-positive"
                          : stock.excess_return < 0
                            ? "text-negative"
                            : "text-fg-secondary";
                      return (
                        <tr key={stock.symbol} className={tableRowHoverClass}>
                          <td
                            className={`${tableBodyCellClass} sticky left-0 z-10 bg-surface font-mono font-medium text-fg`}
                          >
                            <div className="flex items-center gap-2">
                              <span>{stock.symbol}</span>
                              <button
                                type="button"
                                onClick={() => onOpenDetail(stock.symbol)}
                                className="font-sans text-[11px] font-normal text-accent-ink hover:underline"
                              >
                                Details
                              </button>
                            </div>
                          </td>
                          <td
                            className={`${tableBodyCellClass} text-right font-mono tabular-nums text-fg`}
                          >
                            {formatSignedPercent(stock.total_return)}
                          </td>
                          <td
                            className={`${tableBodyCellClass} text-right font-mono tabular-nums ${excessClass}`}
                          >
                            {formatSignedPercent(stock.excess_return)}
                          </td>
                          <td
                            className={`${tableBodyCellClass} text-right font-mono tabular-nums text-fg`}
                          >
                            {formatSignedPercent(stock.annualized_return)}
                          </td>
                          <td
                            className={`${tableBodyCellClass} text-right font-mono tabular-nums text-fg`}
                          >
                            {formatPercent(stock.volatility)}
                          </td>
                          <td
                            className={`${tableBodyCellClass} text-right font-mono tabular-nums text-fg`}
                          >
                            {formatPercent(stock.max_drawdown)}
                          </td>
                          <td
                            className={`${tableBodyCellClass} text-right font-mono tabular-nums text-fg`}
                          >
                            {stock.beta !== null ? stock.beta.toFixed(2) : "\u2014"}
                          </td>
                          <td className={`${tableBodyCellClass} text-right`}>
                            <button
                              type="button"
                              onClick={() => onRemoveSymbol(stock.symbol)}
                              aria-label={`Remove ${stock.symbol}`}
                              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-fg-muted transition-colors duration-150 ease-unslop hover:bg-raised hover:text-negative focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                            >
                              <XIcon size={12} />
                              Remove
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {(data.dropped.length > 0 || nonDropWarnings.length > 0) && (
                <details className="rounded-md border border-warn-border bg-warn-subtle px-3 py-2 text-xs text-warn">
                  <summary className="cursor-pointer font-medium">
                    {data.dropped.length} dropped · {nonDropWarnings.length} note
                    {nonDropWarnings.length === 1 ? "" : "s"}
                  </summary>
                  <ul className="mt-2 list-disc space-y-1 pl-4">
                    {data.dropped.map((item) => (
                      <li key={`drop-${item.code}`}>
                        <span className="font-mono font-medium">{item.code}</span>: {item.reason}
                      </li>
                    ))}
                    {nonDropWarnings.map((warning, idx) => (
                      <li key={`warn-${idx}`}>{warning}</li>
                    ))}
                  </ul>
                </details>
              )}
            </div>
          ) : null}

          {selected.length > 0 && (
            <PriceRangeTable
              data={rangeData}
              loading={rangeLoading}
              error={rangeError}
              onOpenDetail={onOpenDetail}
              onRemoveSymbol={onRemoveSymbol}
            />
          )}
        </div>
      )}
    </div>
  );
}
