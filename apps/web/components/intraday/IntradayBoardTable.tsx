"use client";

import {
  memo,
  useCallback,
  useDeferredValue,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { Card } from "@/components/ui/Card";
import {
  inputCompactClass,
  selectClass,
  tableHeaderCellClass,
  tableHeaderRowClass,
  tableRowHoverClass,
} from "@/components/ui/Field";
import { ChevronDownIcon, ChevronUpIcon } from "@/components/ui/Icons";
import {
  computeVirtualWindow,
  filterAndSortIndexedBoardItems,
  formatCompactShares,
  formatCompactVndValue,
  formatSignedChangePct,
  formatSignedCompactShares,
  formatSignedVnd,
  formatVndPrice,
  getPriceTone,
  indexIntradayQuotes,
  sanitizeBoardExchangeFilter,
  type BoardSortField,
  type IntradayQuote,
  type QuoteFlashDirection,
  type SectorSummaryItem,
  type SortDirection,
  type VnPriceTone,
} from "@/lib/intraday";

const ROW_HEIGHT = 45;
const MOBILE_ROW_HEIGHT = 92;
const DEFAULT_VIEWPORT_HEIGHT = 640;
const OVERSCAN_ROWS = 8;
const CELL_CLASS = "px-4 py-2.5 whitespace-nowrap";

const TONE_TEXT_CLASS: Record<VnPriceTone, string> = {
  ceiling: "text-fuchsia-600 dark:text-fuchsia-400 font-medium",
  floor: "text-cyan-600 dark:text-cyan-400 font-medium",
  up: "text-positive",
  down: "text-negative",
  ref: "text-amber-600 dark:text-amber-400",
};

const SORTABLE_COLUMNS: Array<{
  key: BoardSortField;
  label: string;
  align: "left" | "right";
  className?: string;
}> = [
  { key: "symbol", label: "Ticker", align: "left" },
  { key: "effective_price", label: "Price", align: "right" },
  { key: "change", label: "Chg", align: "right" },
  { key: "change_pct", label: "% Chg", align: "right" },
  { key: "high_price", label: "High", align: "right" },
  { key: "low_price", label: "Low", align: "right" },
  { key: "total_volume", label: "Volume", align: "right" },
  { key: "total_value", label: "Value (VND)", align: "right" },
  { key: "foreign_net_vol", label: "Foreign Net", align: "right" },
];

const TOTAL_COLUMNS = 12;

function getLevelToneClass(price: number, quote: IntradayQuote): string {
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

const IntradayBoardRow = memo(function IntradayBoardRow({
  quote,
  flash,
  isSelected,
  onSelectSymbol,
}: {
  quote: IntradayQuote;
  flash: QuoteFlashDirection | undefined;
  isSelected: boolean;
  onSelectSymbol: (symbol: string) => void;
}) {
  const tone = getPriceTone(quote);
  const priceClass = TONE_TEXT_CLASS[tone];
  const flashBg =
    flash === "up"
      ? "bg-positive-subtle"
      : flash === "down"
        ? "bg-negative-subtle"
        : "";
  const foreignTone =
    quote.foreign_net_vol > 0
      ? "text-positive"
      : quote.foreign_net_vol < 0
        ? "text-negative"
        : "text-fg-muted";
  const highTone = getLevelToneClass(quote.high_price, quote);
  const lowTone = getLevelToneClass(quote.low_price, quote);

  return (
    <tr
      onClick={() => onSelectSymbol(quote.symbol)}
      style={{ height: ROW_HEIGHT }}
      className={`${tableRowHoverClass} cursor-pointer ${flashBg} ${
        isSelected ? "bg-accent-subtle/60" : ""
      }`}
    >
      <td
        className={`${CELL_CLASS} sticky left-0 z-10 border-r border-hairline xl:border-r-0 bg-surface`}
      >
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onSelectSymbol(quote.symbol);
            }}
            className={`font-mono text-sm font-medium hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent rounded ${priceClass}`}
          >
            {quote.symbol}
          </button>
          <span className="rounded bg-raised px-1.5 py-0.5 font-mono text-xs text-fg-muted">
            {quote.exchange}
          </span>
        </div>
      </td>
      <td
        className={`${CELL_CLASS} hidden lg:table-cell max-w-[180px] truncate text-xs text-fg-secondary`}
        title={quote.sector ?? "Unclassified"}
      >
        {quote.sector ?? "Unclassified"}
      </td>
      <td
        className={`${CELL_CLASS} hidden md:table-cell text-right font-mono tabular-nums text-amber-600 dark:text-amber-400`}
      >
        {formatVndPrice(quote.ref_price)}
      </td>
      <td
        className={`${CELL_CLASS} hidden xl:table-cell text-right font-mono text-xs tabular-nums`}
      >
        <span className="text-fuchsia-600 dark:text-fuchsia-400">
          {formatVndPrice(quote.ceiling_price)}
        </span>
        <span className="mx-1 text-fg-muted">/</span>
        <span className="text-cyan-600 dark:text-cyan-400">
          {formatVndPrice(quote.floor_price)}
        </span>
      </td>
      <td className={`${CELL_CLASS} text-right font-mono tabular-nums ${priceClass}`}>
        {formatVndPrice(quote.effective_price)}
      </td>
      <td className={`${CELL_CLASS} text-right font-mono tabular-nums ${priceClass}`}>
        {formatSignedVnd(quote.change)}
      </td>
      <td className={`${CELL_CLASS} text-right font-mono tabular-nums ${priceClass}`}>
        {formatSignedChangePct(quote.change_pct, 2)}
      </td>
      <td
        className={`${CELL_CLASS} text-right font-mono tabular-nums ${highTone}`}
      >
        {formatVndPrice(quote.high_price)}
      </td>
      <td
        className={`${CELL_CLASS} text-right font-mono tabular-nums ${lowTone}`}
      >
        {formatVndPrice(quote.low_price)}
      </td>
      <td className={`${CELL_CLASS} text-right font-mono tabular-nums text-fg`}>
        {formatCompactShares(quote.total_volume)}
      </td>
      <td className={`${CELL_CLASS} text-right font-mono tabular-nums text-fg-secondary`}>
        {formatCompactVndValue(quote.total_value)}
      </td>
      <td className={`${CELL_CLASS} text-right font-mono tabular-nums ${foreignTone}`}>
        {formatSignedCompactShares(quote.foreign_net_vol)}
      </td>
    </tr>
  );
});

const IntradayMobileRow = memo(function IntradayMobileRow({
  quote,
  flash,
  isSelected,
  onSelectSymbol,
}: {
  quote: IntradayQuote;
  flash: QuoteFlashDirection | undefined;
  isSelected: boolean;
  onSelectSymbol: (symbol: string) => void;
}) {
  const tone = getPriceTone(quote);
  const priceClass = TONE_TEXT_CLASS[tone];
  const flashBg =
    flash === "up"
      ? "bg-positive-subtle"
      : flash === "down"
        ? "bg-negative-subtle"
        : "";
  const foreignTone =
    quote.foreign_net_vol > 0
      ? "text-positive"
      : quote.foreign_net_vol < 0
        ? "text-negative"
        : "text-fg-muted";
  const highTone = getLevelToneClass(quote.high_price, quote);
  const lowTone = getLevelToneClass(quote.low_price, quote);

  return (
    <button
      type="button"
      onClick={() => onSelectSymbol(quote.symbol)}
      style={{ height: MOBILE_ROW_HEIGHT }}
      className={`block w-full border-b border-hairline last:border-b-0 px-3.5 py-2.5 text-left transition-colors duration-150 ease-unslop active:bg-raised/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent ${flashBg} ${
        isSelected ? "bg-accent-subtle/60" : ""
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <span className={`font-mono text-sm font-medium ${priceClass}`}>{quote.symbol}</span>
          <span className="rounded bg-raised px-1.5 py-0.5 font-mono text-xs text-fg-muted">
            {quote.exchange}
          </span>
        </div>
        <div className="flex shrink-0 items-baseline gap-1.5 font-mono tabular-nums">
          <span className={`text-sm font-medium ${priceClass}`}>
            {formatVndPrice(quote.effective_price)}
          </span>
          <span className={`text-xs ${priceClass}`}>
            {formatSignedVnd(quote.change)} ({formatSignedChangePct(quote.change_pct, 2)})
          </span>
        </div>
      </div>

      <div className="mt-1.5 grid grid-cols-3 gap-x-2 font-mono text-xs leading-4 tabular-nums">
        <div className="space-y-0.5 text-left">
          <div className="truncate">
            <span className="text-fg-muted">H </span>
            <span className={highTone}>{formatVndPrice(quote.high_price)}</span>
          </div>
          <div className="truncate">
            <span className="text-fg-muted">L </span>
            <span className={lowTone}>{formatVndPrice(quote.low_price)}</span>
          </div>
        </div>
        <div className="space-y-0.5 text-right">
          <div className="truncate">
            <span className="text-fg-muted">Vol </span>
            <span className="text-fg">{formatCompactShares(quote.total_volume)}</span>
          </div>
          <div className="truncate">
            <span className="text-fg-muted">Val </span>
            <span className="text-fg-secondary">{formatCompactVndValue(quote.total_value)}</span>
          </div>
        </div>
        <div className="space-y-0.5 text-right">
          <div className="truncate">
            <span className="text-fg-muted">Ref </span>
            <span className="text-amber-600 dark:text-amber-400">
              {formatVndPrice(quote.ref_price)}
            </span>
          </div>
          <div className="truncate">
            <span className="text-fg-muted">F </span>
            <span className={foreignTone}>{formatSignedCompactShares(quote.foreign_net_vol)}</span>
          </div>
        </div>
      </div>
    </button>
  );
});

export const IntradayBoardTable = memo(function IntradayBoardTable({
  items,
  sectors,
  selectedSector,
  onSectorChange,
  exchange,
  onExchangeChange,
  sortBy,
  sortDir,
  onSortChange,
  flashes,
  selectedSymbol,
  onSelectSymbol,
}: {
  items: readonly IntradayQuote[];
  sectors: readonly SectorSummaryItem[];
  selectedSector: string | null;
  onSectorChange: (next: string | null) => void;
  exchange: string;
  onExchangeChange: (next: string) => void;
  sortBy: BoardSortField;
  sortDir: SortDirection;
  onSortChange: (field: BoardSortField) => void;
  flashes: Readonly<Record<string, QuoteFlashDirection>>;
  selectedSymbol: string | null;
  onSelectSymbol: (symbol: string) => void;
}) {
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);

  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const rafRef = useRef<number | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportHeight, setViewportHeight] = useState(DEFAULT_VIEWPORT_HEIGHT);
  const [isMobile, setIsMobile] = useState(false);

  // Match Tailwind `md` breakpoint (768px) so virtualization uses the active layout row height
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(max-width: 767px)");
    const sync = () => setIsMobile(mq.matches);
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  const indexedItems = useMemo(() => indexIntradayQuotes(items), [items]);

  const exchanges = useMemo(() => {
    const set = new Set<string>();
    for (const entry of indexedItems) {
      if (entry.exchangeUpper) set.add(entry.exchangeUpper);
    }
    return ["ALL", ...Array.from(set).sort()];
  }, [indexedItems]);

  const effectiveExchange = useMemo(
    () => sanitizeBoardExchangeFilter(exchange, exchanges),
    [exchange, exchanges],
  );

  // Reset stale exchange filter (e.g. legacy "HNX") when not present in active boards
  useEffect(() => {
    if (items.length > 0 && effectiveExchange !== exchange) {
      onExchangeChange(effectiveExchange);
    }
  }, [items.length, exchange, effectiveExchange, onExchangeChange]);

  const sectorNames = useMemo(() => {
    const set = new Set<string>(sectors.map((s) => s.sector));
    for (const q of items) {
      if (q.sector) set.add(q.sector);
    }
    return Array.from(set).sort();
  }, [sectors, items]);

  const visibleItems = useMemo(
    () =>
      filterAndSortIndexedBoardItems(indexedItems, {
        search: deferredSearch,
        sector: selectedSector,
        exchange: effectiveExchange,
        sortBy,
        sortDir,
      }),
    [indexedItems, deferredSearch, selectedSector, effectiveExchange, sortBy, sortDir],
  );

  // Track scroll container height for accurate virtualization window
  useEffect(() => {
    const el = scrollContainerRef.current;
    if (!el) return;

    const updateHeight = () => {
      if (el.clientHeight > 0) {
        setViewportHeight(el.clientHeight);
      }
    };
    updateHeight();

    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(updateHeight);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // Cancel any pending rAF scroll update on unmount
  useEffect(() => {
    return () => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
      }
    };
  }, []);

  // Reset scroll to top when filter or sort criteria change
  useEffect(() => {
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollTop = 0;
    }
    setScrollTop(0);
  }, [deferredSearch, selectedSector, effectiveExchange, sortBy, sortDir]);

  const handleScroll = useCallback(() => {
    if (rafRef.current !== null) return;
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = null;
      const el = scrollContainerRef.current;
      if (el) {
        setScrollTop(el.scrollTop);
      }
    });
  }, []);

  const activeRowHeight = isMobile ? MOBILE_ROW_HEIGHT : ROW_HEIGHT;

  const { startIndex, endIndex, topSpacerHeight, bottomSpacerHeight } = useMemo(
    () =>
      computeVirtualWindow({
        totalCount: visibleItems.length,
        scrollTop,
        viewportHeight,
        rowHeight: activeRowHeight,
        overscan: OVERSCAN_ROWS,
      }),
    [visibleItems.length, scrollTop, viewportHeight, activeRowHeight],
  );

  const renderedRows = useMemo(
    () => visibleItems.slice(startIndex, endIndex),
    [visibleItems, startIndex, endIndex],
  );

  return (
    <Card className="space-y-4">
      <div className="flex flex-col gap-3 md:flex-row md:flex-wrap md:items-center md:justify-between">
        <div className="flex w-full flex-col gap-2 md:w-auto md:flex-row md:flex-wrap md:items-center">
          <label className="sr-only" htmlFor="intraday-search">
            Search ticker, company, or sector...
          </label>
          <input
            id="intraday-search"
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search ticker, company, or sector..."
            className={`${inputCompactClass} h-11 md:h-8 w-full md:w-56`}
          />

          <div className="grid grid-cols-2 gap-2 md:flex md:items-center">
            <label className="sr-only" htmlFor="intraday-exchange-filter">
              Filter by exchange
            </label>
            <select
              id="intraday-exchange-filter"
              value={effectiveExchange}
              onChange={(e) => onExchangeChange(e.target.value)}
              className={`${selectClass} h-11 md:h-8 w-full md:w-auto text-base md:text-xs`}
            >
              {exchanges.map((ex) => (
                <option key={ex} value={ex}>
                  {ex === "ALL" ? "All Exchanges" : ex}
                </option>
              ))}
            </select>

            <label className="sr-only" htmlFor="intraday-sector-filter">
              Filter by sector
            </label>
            <select
              id="intraday-sector-filter"
              value={selectedSector ?? ""}
              onChange={(e) => onSectorChange(e.target.value ? e.target.value : null)}
              className={`${selectClass} h-11 md:h-8 w-full md:w-auto md:max-w-[220px] text-base md:text-xs`}
            >
              <option value="">All Sectors</option>
              {sectorNames.map((sec) => (
                <option key={sec} value={sec}>
                  {sec}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-2 md:hidden">
            <label className="sr-only" htmlFor="intraday-mobile-sort">
              Sort quotes by
            </label>
            <select
              id="intraday-mobile-sort"
              value={sortBy}
              onChange={(e) => onSortChange(e.target.value as BoardSortField)}
              className={`${selectClass} h-11 min-w-0 flex-1 text-base`}
            >
              {SORTABLE_COLUMNS.map((col) => (
                <option key={col.key} value={col.key}>
                  Sort: {col.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => onSortChange(sortBy)}
              aria-label={`Sort direction ${sortDir === "asc" ? "ascending" : "descending"}`}
              className="inline-flex h-11 min-w-[44px] items-center justify-center gap-1 rounded-lg border border-strong bg-raised px-3 text-xs font-medium text-fg-secondary transition-colors duration-150 ease-unslop hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <span>{sortDir === "asc" ? "Asc" : "Desc"}</span>
              {sortDir === "asc" ? <ChevronUpIcon size={14} /> : <ChevronDownIcon size={14} />}
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-fg-muted md:justify-end">
          <span className="font-mono tabular-nums">
            Showing {visibleItems.length} of {items.length}
          </span>
          <div className="flex items-center gap-2 font-mono text-xs">
            <span className="text-fuchsia-600 dark:text-fuchsia-400">Ceil</span>
            <span className="text-positive">Up</span>
            <span className="text-amber-600 dark:text-amber-400">Ref</span>
            <span className="text-negative">Down</span>
            <span className="text-cyan-600 dark:text-cyan-400">Floor</span>
          </div>
        </div>
      </div>

      <div
        ref={scrollContainerRef}
        onScroll={handleScroll}
        className="max-h-[65dvh] md:max-h-[640px] overflow-auto overscroll-contain rounded-lg border border-hairline"
      >
        {/* Mobile card-row list (< md): zero horizontal scroll, High/Low visible at a glance */}
        <div className="md:hidden">
          {visibleItems.length === 0 ? (
            <div className="px-4 py-10 text-center text-sm text-fg-muted">
              No tickers match your current filter.
            </div>
          ) : (
            <>
              {topSpacerHeight > 0 && (
                <div aria-hidden="true" style={{ height: topSpacerHeight }} />
              )}
              {renderedRows.map((quote) => (
                <IntradayMobileRow
                  key={quote.symbol}
                  quote={quote}
                  flash={flashes[quote.symbol]}
                  isSelected={selectedSymbol === quote.symbol}
                  onSelectSymbol={onSelectSymbol}
                />
              ))}
              {bottomSpacerHeight > 0 && (
                <div aria-hidden="true" style={{ height: bottomSpacerHeight }} />
              )}
            </>
          )}
        </div>

        {/* Tablet & desktop table (md+) */}
        <table className="hidden md:table w-full border-collapse text-sm">
          <thead className="sticky top-0 z-10 bg-raised">
            <tr className={tableHeaderRowClass}>
              <th className={`${tableHeaderCellClass} sticky left-0 z-20 border-r border-hairline xl:border-r-0 bg-raised`}>
                <button
                  type="button"
                  onClick={() => onSortChange("symbol")}
                  className="inline-flex items-center gap-1 font-medium text-fg-secondary hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent rounded"
                >
                  <span>Ticker</span>
                  {sortBy === "symbol" &&
                    (sortDir === "asc" ? (
                      <ChevronUpIcon size={12} />
                    ) : (
                      <ChevronDownIcon size={12} />
                    ))}
                </button>
              </th>
              <th className={`${tableHeaderCellClass} hidden lg:table-cell`}>Sector</th>
              <th className={`${tableHeaderCellClass} hidden md:table-cell text-right`}>Ref</th>
              <th className={`${tableHeaderCellClass} hidden xl:table-cell text-right`}>Ceil / Floor</th>
              {SORTABLE_COLUMNS.slice(1).map((col) => {
                const active = sortBy === col.key;
                return (
                  <th
                    key={col.key}
                    className={`${tableHeaderCellClass} text-right${col.className ? ` ${col.className}` : ""}`}
                  >
                    <button
                      type="button"
                      onClick={() => onSortChange(col.key)}
                      className={`inline-flex items-center justify-end gap-1 font-medium hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent rounded ${
                        active ? "text-fg" : "text-fg-secondary"
                      }`}
                    >
                      <span>{col.label}</span>
                      {active &&
                        (sortDir === "asc" ? (
                          <ChevronUpIcon size={12} />
                        ) : (
                          <ChevronDownIcon size={12} />
                        ))}
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {visibleItems.length === 0 ? (
              <tr>
                <td colSpan={TOTAL_COLUMNS} className="px-4 py-10 text-center text-sm text-fg-muted">
                  No tickers match your current filter.
                </td>
              </tr>
            ) : (
              <>
                {topSpacerHeight > 0 && (
                  <tr aria-hidden="true">
                    <td
                      colSpan={TOTAL_COLUMNS}
                      style={{ height: topSpacerHeight, padding: 0, border: 0 }}
                    />
                  </tr>
                )}
                {renderedRows.map((quote) => (
                  <IntradayBoardRow
                    key={quote.symbol}
                    quote={quote}
                    flash={flashes[quote.symbol]}
                    isSelected={selectedSymbol === quote.symbol}
                    onSelectSymbol={onSelectSymbol}
                  />
                ))}
                {bottomSpacerHeight > 0 && (
                  <tr aria-hidden="true">
                    <td
                      colSpan={TOTAL_COLUMNS}
                      style={{ height: bottomSpacerHeight, padding: 0, border: 0 }}
                    />
                  </tr>
                )}
              </>
            )}
          </tbody>
        </table>
      </div>
    </Card>
  );
});
