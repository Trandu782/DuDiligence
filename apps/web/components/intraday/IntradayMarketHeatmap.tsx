"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { TooltipBox } from "@/components/charts/TooltipBox";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import {
  formatCompactShares,
  formatCompactVndValue,
  formatIctTime,
  formatSessionPhase,
  formatSignedChangePct,
  formatSignedCompactShares,
  formatVndPrice,
  selectIntradayHeatmapItems,
  type IntradayHeatmapSizeBy,
  type IntradayHeatmapUniverse,
  type IntradayQuote,
  type QuoteFlashDirection,
  type SessionPhase,
} from "@/lib/intraday";
import {
  buildSectorHeatmapLayout,
  computeTooltipPosition,
  heatmapTileColor,
} from "@/lib/market-heatmap";
import { formatMarketCapTrillion } from "@/lib/sector-analysis";

export function IntradayMarketHeatmap({
  items,
  asOf,
  sessionPhase,
  isProvisional,
  flashes,
  selectedSector,
  onSelectSymbol,
}: {
  items: readonly IntradayQuote[];
  asOf: string | null;
  sessionPhase: SessionPhase;
  isProvisional: boolean;
  flashes?: Record<string, QuoteFlashDirection>;
  selectedSector?: string | null;
  onSelectSymbol: (symbol: string) => void;
}) {
  const [universe, setUniverse] = useState<IntradayHeatmapUniverse>("top100");
  const [sizeBy, setSizeBy] = useState<IntradayHeatmapSizeBy>("market_cap");
  const [size, setSize] = useState<{ width: number; height: number }>({
    width: 0,
    height: 460,
  });
  const [hovered, setHovered] = useState<{
    ticker: string;
    exchange: string;
    sector: string;
    company_name?: string | null;
    change_percent?: number | null;
    x: number;
    y: number;
  } | null>(null);
  const [tooltipDims, setTooltipDims] = useState<{ width: number; height: number }>({
    width: 240,
    height: 170,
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

  const quoteBySymbol = useMemo(() => {
    const map = new Map<string, IntradayQuote>();
    for (const q of items) {
      map.set(q.symbol, q);
    }
    return map;
  }, [items]);

  const mappedItems = useMemo(
    () => selectIntradayHeatmapItems(items, universe, sizeBy),
    [items, universe, sizeBy],
  );

  const groups = useMemo(
    () => buildSectorHeatmapLayout(mappedItems, size.width, size.height, 20),
    [mappedItems, size.width, size.height],
  );

  const selectedSectorLower = selectedSector?.trim().toLowerCase() || null;
  const hoveredQuote = hovered ? quoteBySymbol.get(hovered.ticker) ?? null : null;
  const hoveredCompanyName = hovered?.company_name?.trim() || null;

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

  const subtitle = `Live as of ${formatIctTime(asOf)} ICT · ${formatSessionPhase(sessionPhase)} · Tile size = ${
    sizeBy === "market_cap" ? "market cap" : "traded value"
  }`;

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-medium text-fg">Live market heatmap</h2>
            <Badge tone={isProvisional ? "warn" : "positive"}>
              {isProvisional ? "Provisional" : "Settled"}
            </Badge>
          </div>
          <p className="mt-1 font-mono text-xs text-fg-muted">{subtitle}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label="Live heatmap universe"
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
            aria-label="Live heatmap tile size"
            className="inline-flex items-center rounded-lg border border-hairline bg-raised p-0.5 text-xs"
          >
            <button
              type="button"
              onClick={() => setSizeBy("market_cap")}
              aria-pressed={sizeBy === "market_cap"}
              className={`min-h-[30px] rounded-md px-2.5 font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                sizeBy === "market_cap"
                  ? "border border-hairline bg-surface text-fg"
                  : "border border-transparent text-fg-secondary hover:text-fg"
              }`}
            >
              Market Cap
            </button>
            <button
              type="button"
              onClick={() => setSizeBy("total_value")}
              aria-pressed={sizeBy === "total_value"}
              className={`min-h-[30px] rounded-md px-2.5 font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                sizeBy === "total_value"
                  ? "border border-hairline bg-surface text-fg"
                  : "border border-transparent text-fg-secondary hover:text-fg"
              }`}
            >
              Traded Value
            </button>
          </div>
        </div>
      </div>

      <div
        ref={containerRef}
        className="relative h-[360px] w-full overflow-hidden rounded-lg border border-hairline bg-raised sm:h-[460px]"
        onMouseLeave={() => setHovered(null)}
      >
        {groups.length === 0 && (
          <div className="flex h-full items-center justify-center px-4 text-center text-xs text-fg-muted">
            No tickers available for this live heatmap selection.
          </div>
        )}

        {groups.map((group) => {
          const dimmed =
            selectedSectorLower !== null && group.sector.toLowerCase() !== selectedSectorLower;
          return (
            <div
              key={group.sector}
              style={{
                left: group.rect.x,
                top: group.rect.y,
                width: group.rect.w,
                height: group.rect.h,
              }}
              className={`pointer-events-none absolute border border-page/90 transition-opacity duration-150 ${
                dimmed ? "opacity-30" : ""
              }`}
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
                      {formatSignedChangePct(group.sectorChangePercent)}
                    </span>
                  )}
                </div>
              )}
            </div>
          );
        })}

        {groups.flatMap((group) => {
          const dimmed =
            selectedSectorLower !== null && group.sector.toLowerCase() !== selectedSectorLower;
          return group.tiles.map((tile) => {
            const item = tile.data;
            const color = heatmapTileColor(item.change_percent, "1D");
            const showBoth = tile.w >= 54 && tile.h >= 38;
            const showTickerOnly = !showBoth && tile.w >= 34 && tile.h >= 20;
            const isFlashing = Boolean(flashes?.[item.ticker]);
            return (
              <button
                key={item.ticker}
                type="button"
                onClick={() => onSelectSymbol(item.ticker)}
                onMouseEnter={() =>
                  setHovered({
                    ticker: item.ticker,
                    exchange: item.exchange,
                    sector: item.sector,
                    company_name: item.company_name,
                    change_percent: item.change_percent,
                    x: tile.x + tile.w / 2,
                    y: tile.y + tile.h / 2,
                  })
                }
                onMouseMove={(event) => {
                  const rect = containerRef.current?.getBoundingClientRect();
                  if (!rect) return;
                  setHovered({
                    ticker: item.ticker,
                    exchange: item.exchange,
                    sector: item.sector,
                    company_name: item.company_name,
                    change_percent: item.change_percent,
                    x: event.clientX - rect.left,
                    y: event.clientY - rect.top,
                  });
                }}
                onFocus={() =>
                  setHovered({
                    ticker: item.ticker,
                    exchange: item.exchange,
                    sector: item.sector,
                    company_name: item.company_name,
                    change_percent: item.change_percent,
                    x: tile.x + tile.w / 2,
                    y: tile.y + tile.h / 2,
                  })
                }
                onBlur={() => setHovered(null)}
                aria-label={`${item.ticker}, ${item.sector}, ${formatSignedChangePct(item.change_percent ?? NaN)}`}
                style={{
                  left: tile.x,
                  top: tile.y,
                  width: tile.w,
                  height: tile.h,
                  backgroundColor: color.bg,
                  color: color.text,
                }}
                className={`absolute flex flex-col items-center justify-center overflow-hidden border border-page/75 px-0.5 text-center transition-[filter,border-color,opacity] duration-150 hover:z-10 hover:border-white hover:brightness-110 focus-visible:z-10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white ${
                  dimmed ? "opacity-30 hover:opacity-90" : ""
                } ${isFlashing ? "ring-1 ring-inset ring-white/80 brightness-110" : ""}`}
              >
                {showBoth && (
                  <>
                    <span className="max-w-full truncate font-mono text-[11px] font-semibold leading-tight">
                      {item.ticker}
                    </span>
                    <span className="max-w-full truncate font-mono text-[10px] leading-tight opacity-95 tabular-nums">
                      {formatSignedChangePct(item.change_percent ?? NaN)}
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
          });
        })}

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
                  {hovered.ticker}
                </span>
                <span className="shrink-0 font-mono text-[11px] font-medium text-fg-secondary">
                  {hovered.exchange}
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
              <p className="mt-0.5 truncate text-[11px] text-fg-muted" title={hovered.sector}>
                {hovered.sector}
              </p>
              <dl className="mt-1.5 space-y-0.5 border-t border-hairline pt-1.5 font-mono text-[11px] tabular-nums">
                <div className="flex justify-between gap-2">
                  <dt className="text-fg-secondary">Price</dt>
                  <dd className="font-medium text-fg">
                    {hoveredQuote
                      ? `${formatVndPrice(hoveredQuote.effective_price)} VND`
                      : "\u2014"}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-fg-secondary">Change</dt>
                  <dd
                    className={`font-semibold ${
                      (hoveredQuote?.change_pct ?? hovered.change_percent ?? 0) > 0
                        ? "text-positive"
                        : (hoveredQuote?.change_pct ?? hovered.change_percent ?? 0) < 0
                          ? "text-negative"
                          : "text-fg"
                    }`}
                  >
                    {formatSignedChangePct(
                      hoveredQuote?.change_pct ?? hovered.change_percent ?? NaN,
                    )}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-fg-secondary">Mkt cap</dt>
                  <dd className="font-medium text-fg">
                    {formatMarketCapTrillion(hoveredQuote?.market_cap)}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-fg-secondary">Value</dt>
                  <dd className="font-medium text-fg">
                    {hoveredQuote ? formatCompactVndValue(hoveredQuote.total_value) : "\u2014"}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-fg-secondary">Volume</dt>
                  <dd className="font-medium text-fg">
                    {hoveredQuote ? formatCompactShares(hoveredQuote.total_volume) : "\u2014"}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-fg-secondary">Foreign net</dt>
                  <dd
                    className={`font-medium ${
                      (hoveredQuote?.foreign_net_vol ?? 0) > 0
                        ? "text-positive"
                        : (hoveredQuote?.foreign_net_vol ?? 0) < 0
                          ? "text-negative"
                          : "text-fg"
                    }`}
                  >
                    {hoveredQuote
                      ? formatSignedCompactShares(hoveredQuote.foreign_net_vol)
                      : "\u2014"}
                  </dd>
                </div>
              </dl>
            </TooltipBox>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-fg-muted">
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
        <span>Click any tile to inspect intraday details</span>
      </div>
    </Card>
  );
}
