"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { Card } from "@/components/ui/Card";
import {
  fetchMarketHeatmap,
  type HeatmapTickerItem,
  type HeatmapTimeframe,
  type HeatmapUniverse,
  type MarketHeatmapPayload,
} from "@/lib/api";
import { useAppStore } from "@/lib/app-store-context";
import {
  buildSectorHeatmapLayout,
  computeTooltipPosition,
  heatmapTileColor,
} from "@/lib/market-heatmap";
import { formatMarketCapTrillion } from "@/lib/sector-analysis";

import { TooltipBox } from "./TooltipBox";

type HeatmapTimeframeMode = "1D" | "1W" | "1M" | "YTD" | "SECTOR";

const TIMEFRAME_PILLS: Array<{ id: HeatmapTimeframeMode; label: string }> = [
  { id: "1D", label: "1D" },
  { id: "1W", label: "1W" },
  { id: "1M", label: "1M" },
  { id: "YTD", label: "YTD" },
  { id: "SECTOR", label: "Sector window" },
];

function formatSignedChange(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "\u2014";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(2)}%`;
}

function formatClosePrice(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "\u2014";
  return `${Math.round(value).toLocaleString("en-US")} VND`;
}

export function MarketHeatmap({
  sectorWindow,
  onSelectTicker,
}: {
  sectorWindow?: { start: string; end: string } | null;
  onSelectTicker?: (ticker: string, companyName?: string | null) => void;
}) {
  const { dbBackend } = useAppStore();
  const [universe, setUniverse] = useState<HeatmapUniverse>("top100");
  const [timeframeMode, setTimeframeMode] = useState<HeatmapTimeframeMode>("1D");
  const [data, setData] = useState<MarketHeatmapPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [size, setSize] = useState<{ width: number; height: number }>({
    width: 0,
    height: 460,
  });
  const [hovered, setHovered] = useState<{
    item: HeatmapTickerItem;
    x: number;
    y: number;
  } | null>(null);
  const [tooltipDims, setTooltipDims] = useState<{ width: number; height: number }>({
    width: 240,
    height: 140,
  });

  const containerRef = useRef<HTMLDivElement>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const el = tooltipRef.current;
    if (!el || !hovered) return;
    const width = el.offsetWidth;
    const height = el.offsetHeight;
    if (
      width > 0 &&
      height > 0 &&
      (width !== tooltipDims.width || height !== tooltipDims.height)
    ) {
      setTooltipDims({ width, height });
    }
  }, [hovered, tooltipDims.width, tooltipDims.height]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const update = () => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        setSize({ width: rect.width, height: rect.height });
      }
    };
    update();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (!entry) return;
      const { width, height } = entry.contentRect;
      if (width > 0 && height > 0) {
        setSize({ width, height });
      }
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const effectiveTimeframe: HeatmapTimeframe =
    timeframeMode === "SECTOR" ? "CUSTOM" : timeframeMode;

  useEffect(() => {
    if (timeframeMode === "SECTOR" && (!sectorWindow?.start || !sectorWindow?.end)) {
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    const requestQuery =
      timeframeMode === "SECTOR" && sectorWindow
        ? {
            universe,
            timeframe: "CUSTOM" as const,
            custom_start: sectorWindow.start,
            custom_end: sectorWindow.end,
          }
        : {
            universe,
            timeframe: timeframeMode === "SECTOR" ? ("CUSTOM" as const) : timeframeMode,
          };
    fetchMarketHeatmap(requestQuery, controller.signal)
      .then((payload) => {
        setData(payload);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setData(null);
        setError(err instanceof Error ? err.message : "Failed to load market heatmap.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [universe, timeframeMode, sectorWindow, dbBackend]);

  const groups = useMemo(
    () => buildSectorHeatmapLayout(data?.items ?? [], size.width, size.height, 20),
    [data, size.width, size.height],
  );

  const subtitle = useMemo(() => {
    if (!data) return "Market-wide cap-weighted price change snapshot across ICB sectors.";
    if (data.timeframe === "1D") {
      return `Data as of ${data.data_as_of} · Tile size = market cap`;
    }
    return `Data as of ${data.data_as_of} · Window ${data.window_start} to ${data.window_end}`;
  }, [data]);

  const maxLegendPct =
    effectiveTimeframe === "1W" || effectiveTimeframe === "1M" ? 15 : 25;

  const hoveredCompanyName = hovered?.item.company_name?.trim() || null;

  const tooltipPos = hovered
    ? computeTooltipPosition({
        x: hovered.x,
        y: hovered.y,
        containerWidth: size.width,
        containerHeight: size.height,
        tooltipWidth: tooltipDims.width,
        tooltipHeight: tooltipDims.height,
        offset: 14,
        padding: 8,
      })
    : null;

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-medium text-fg">Market heatmap</h2>
          <p className="mt-1 font-mono text-xs text-fg-muted">{subtitle}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label="Heatmap universe"
            className="inline-flex items-center rounded-lg border border-hairline bg-raised p-0.5 text-xs"
          >
            <button
              type="button"
              onClick={() => setUniverse("top100")}
              aria-pressed={universe === "top100"}
              className={`min-h-[30px] rounded-md px-2.5 font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                universe === "top100"
                  ? "border border-hairline bg-surface text-fg"
                  : "border border-transparent text-fg-secondary hover:text-fg"
              }`}
            >
              Top 100 Cap
            </button>
            <button
              type="button"
              onClick={() => setUniverse("vn30")}
              aria-pressed={universe === "vn30"}
              className={`min-h-[30px] rounded-md px-2.5 font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                universe === "vn30"
                  ? "border border-hairline bg-surface text-fg"
                  : "border border-transparent text-fg-secondary hover:text-fg"
              }`}
            >
              VN30
            </button>
          </div>

          <div
            role="group"
            aria-label="Heatmap timeframe"
            className="inline-flex flex-wrap items-center rounded-lg border border-hairline bg-raised p-0.5 text-xs"
          >
            {TIMEFRAME_PILLS.map((pill) => {
              const disabled = pill.id === "SECTOR" && !sectorWindow;
              const active = timeframeMode === pill.id;
              return (
                <button
                  key={pill.id}
                  type="button"
                  disabled={disabled}
                  onClick={() => setTimeframeMode(pill.id)}
                  aria-pressed={active}
                  className={`min-h-[30px] rounded-md px-2.5 font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-40 ${
                    active
                      ? "border border-hairline bg-surface text-fg"
                      : "border border-transparent text-fg-secondary hover:text-fg"
                  }`}
                >
                  {pill.label}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      <div
        ref={containerRef}
        className="relative h-[360px] w-full overflow-hidden rounded-lg border border-hairline bg-raised sm:h-[460px]"
        onMouseLeave={() => setHovered(null)}
      >
        {loading && !data && (
          <div className="flex h-full items-center justify-center text-xs text-fg-muted">
            Loading market heatmap&hellip;
          </div>
        )}

        {!loading && error && (
          <div className="flex h-full items-center justify-center px-4 text-center text-xs text-fg-muted">
            {error}
          </div>
        )}

        {!error && data && groups.length === 0 && !loading && (
          <div className="flex h-full items-center justify-center px-4 text-center text-xs text-fg-muted">
            No tickers available for this heatmap selection.
          </div>
        )}

        {!error &&
          groups.map((group) => (
            <div
              key={group.sector}
              style={{
                left: group.rect.x,
                top: group.rect.y,
                width: group.rect.w,
                height: group.rect.h,
              }}
              className="pointer-events-none absolute border border-page/90"
            >
              {group.headerHeight > 0 && group.rect.w >= 44 && (
                <div
                  style={{ height: group.headerHeight }}
                  className="flex items-center justify-between gap-1 bg-surface/95 px-1.5 text-[11px] font-medium text-fg-secondary"
                >
                  <span className="truncate">{group.sector}</span>
                  {group.rect.w >= 115 && group.sectorChangePercent !== null && (
                    <span
                      className={`shrink-0 font-mono text-[10px] tabular-nums ${
                        group.sectorChangePercent > 0.05
                          ? "text-positive"
                          : group.sectorChangePercent < -0.05
                            ? "text-negative"
                            : "text-fg-muted"
                      }`}
                    >
                      {formatSignedChange(group.sectorChangePercent)}
                    </span>
                  )}
                </div>
              )}
            </div>
          ))}

        {!error &&
          groups.flatMap((group) =>
            group.tiles.map((tile) => {
              const item = tile.data;
              const color = heatmapTileColor(item.change_percent, effectiveTimeframe);
              const showBoth = tile.w >= 54 && tile.h >= 38;
              const showTickerOnly = !showBoth && tile.w >= 34 && tile.h >= 20;
              return (
                <button
                  key={item.ticker}
                  type="button"
                  onClick={() => onSelectTicker?.(item.ticker, item.company_name)}
                  onMouseEnter={() =>
                    setHovered({
                      item,
                      x: tile.x + tile.w / 2,
                      y: tile.y + tile.h / 2,
                    })
                  }
                  onMouseMove={(event) => {
                    const rect = containerRef.current?.getBoundingClientRect();
                    if (!rect) return;
                    setHovered({
                      item,
                      x: event.clientX - rect.left,
                      y: event.clientY - rect.top,
                    });
                  }}
                  onFocus={() =>
                    setHovered({
                      item,
                      x: tile.x + tile.w / 2,
                      y: tile.y + tile.h / 2,
                    })
                  }
                  onBlur={() => setHovered(null)}
                  aria-label={`${item.ticker}, ${item.sector}, ${formatSignedChange(item.change_percent)}`}
                  style={{
                    left: tile.x,
                    top: tile.y,
                    width: tile.w,
                    height: tile.h,
                    backgroundColor: color.bg,
                    color: color.text,
                  }}
                  className="absolute flex flex-col items-center justify-center overflow-hidden border border-page/75 px-0.5 text-center transition-[filter,border-color] duration-100 hover:z-10 hover:border-white hover:brightness-110 focus-visible:z-10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white"
                >
                  {showBoth && (
                    <>
                      <span className="max-w-full truncate font-mono text-[11px] font-semibold leading-tight">
                        {item.ticker}
                      </span>
                      <span className="max-w-full truncate font-mono text-[10px] leading-tight opacity-95 tabular-nums">
                        {formatSignedChange(item.change_percent)}
                      </span>
                    </>
                  )}
                  {showTickerOnly && (
                    <span className="max-w-full truncate font-mono text-[10px] font-semibold leading-tight">
                      {item.ticker}
                    </span>
                  )}
                </button>
              );
            }),
          )}

        {hovered && tooltipPos && (
          <div
            ref={tooltipRef}
            style={{
              left: tooltipPos.left,
              top: tooltipPos.top,
            }}
            className="pointer-events-none absolute z-20 w-60 max-w-[260px]"
          >
            <TooltipBox>
              <div className="flex items-center justify-between gap-2">
                <span className="min-w-0 truncate font-mono font-semibold text-fg">
                  {hovered.item.ticker}
                </span>
                <span className="shrink-0 font-mono text-[11px] font-medium text-fg-secondary">
                  {hovered.item.exchange}
                </span>
              </div>
              {hoveredCompanyName && (
                <p
                  className="mt-0.5 line-clamp-2 break-words text-xs font-medium leading-snug text-fg"
                  title={hoveredCompanyName}
                >
                  {hoveredCompanyName}
                </p>
              )}
              <p className="mt-0.5 truncate text-[11px] text-fg-muted" title={hovered.item.sector}>
                {hovered.item.sector}
              </p>
              <dl className="mt-1.5 space-y-0.5 border-t border-hairline pt-1.5 font-mono text-[11px] tabular-nums">
                <div className="flex justify-between gap-2">
                  <dt className="text-fg-secondary">Price</dt>
                  <dd className="font-medium text-fg">
                    {formatClosePrice(hovered.item.close_price)}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-fg-secondary">Change</dt>
                  <dd
                    className={`font-semibold ${
                      (hovered.item.change_percent ?? 0) > 0
                        ? "text-positive"
                        : (hovered.item.change_percent ?? 0) < 0
                          ? "text-negative"
                          : "text-fg"
                    }`}
                  >
                    {formatSignedChange(hovered.item.change_percent)}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-fg-secondary">Mkt cap</dt>
                  <dd className="font-medium text-fg">
                    {formatMarketCapTrillion(hovered.item.market_cap)}
                  </dd>
                </div>
              </dl>
            </TooltipBox>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-fg-muted">
        {effectiveTimeframe === "1D" ? (
          <div className="flex flex-wrap items-center gap-3">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-[#0891b2]" aria-hidden="true" />
              Floor (&le;-6.5%)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-[#dc2626]" aria-hidden="true" />
              Down
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-[#ca8a04]" aria-hidden="true" />
              Ref (0%)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-[#16a34a]" aria-hidden="true" />
              Up
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-[#9333ea]" aria-hidden="true" />
              Ceiling (&ge;+6.5%)
            </span>
          </div>
        ) : (
          <div className="flex items-center gap-2 font-mono">
            <span>-{maxLegendPct}%</span>
            <span
              className="h-2.5 w-32 rounded-sm"
              style={{
                background:
                  "linear-gradient(to right, #7f1d1d, #ef4444, #ca8a04, #16a34a, #14532d)",
              }}
              aria-hidden="true"
            />
            <span>+{maxLegendPct}%</span>
          </div>
        )}
        <span>Click any tile to view ticker fundamentals</span>
      </div>
    </Card>
  );
}
