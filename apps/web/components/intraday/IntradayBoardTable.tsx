"use client";

import { useMemo } from "react";

import { Card } from "@/components/ui/Card";
import {
  inputCompactClass,
  selectClass,
  tableBodyCellClass,
  tableHeaderCellClass,
  tableHeaderRowClass,
  tableRowHoverClass,
} from "@/components/ui/Field";
import { ChevronDownIcon, ChevronUpIcon } from "@/components/ui/Icons";
import {
  filterAndSortBoardItems,
  formatCompactShares,
  formatCompactVndValue,
  formatSignedChangePct,
  formatSignedCompactShares,
  formatSignedVnd,
  formatVndPrice,
  getPriceTone,
  type BoardSortField,
  type IntradayQuote,
  type QuoteFlashDirection,
  type SectorSummaryItem,
  type SortDirection,
  type VnPriceTone,
} from "@/lib/intraday";

const TONE_TEXT_CLASS: Record<VnPriceTone, string> = {
  ceiling: "text-fuchsia-600 dark:text-fuchsia-400 font-medium",
  floor: "text-cyan-600 dark:text-cyan-400 font-medium",
  up: "text-positive",
  down: "text-negative",
  ref: "text-amber-600 dark:text-amber-400",
};

const SORTABLE_COLUMNS: Array<{ key: BoardSortField; label: string; align: "left" | "right" }> = [
  { key: "symbol", label: "Ticker", align: "left" },
  { key: "effective_price", label: "Price", align: "right" },
  { key: "change", label: "Chg", align: "right" },
  { key: "change_pct", label: "% Chg", align: "right" },
  { key: "total_volume", label: "Volume", align: "right" },
  { key: "total_value", label: "Value (VND)", align: "right" },
  { key: "foreign_net_vol", label: "Foreign Net", align: "right" },
];

export function IntradayBoardTable({
  items,
  sectors,
  search,
  onSearchChange,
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
  search: string;
  onSearchChange: (next: string) => void;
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
  const exchanges = useMemo(() => {
    const set = new Set<string>();
    for (const q of items) {
      if (q.exchange) set.add(q.exchange.toUpperCase());
    }
    return ["ALL", ...Array.from(set).sort()];
  }, [items]);

  const sectorNames = useMemo(() => {
    const set = new Set<string>(sectors.map((s) => s.sector));
    for (const q of items) {
      if (q.sector) set.add(q.sector);
    }
    return Array.from(set).sort();
  }, [sectors, items]);

  const visibleItems = useMemo(
    () =>
      filterAndSortBoardItems(items, {
        search,
        sector: selectedSector,
        exchange,
        sortBy,
        sortDir,
      }),
    [items, search, selectedSector, exchange, sortBy, sortDir],
  );

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor="intraday-search">
            Search ticker or sector
          </label>
          <input
            id="intraday-search"
            type="search"
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Search ticker or sector..."
            className={`${inputCompactClass} w-56`}
          />

          <label className="sr-only" htmlFor="intraday-exchange-filter">
            Filter by exchange
          </label>
          <select
            id="intraday-exchange-filter"
            value={exchange}
            onChange={(e) => onExchangeChange(e.target.value)}
            className={`${selectClass} h-10 md:h-8 text-xs`}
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
            className={`${selectClass} h-10 md:h-8 max-w-[220px] text-xs`}
          >
            <option value="">All Sectors</option>
            {sectorNames.map((sec) => (
              <option key={sec} value={sec}>
                {sec}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-3 text-xs text-fg-muted">
          <span className="font-mono tabular-nums">
            Showing {visibleItems.length} of {items.length}
          </span>
          <div className="hidden sm:flex items-center gap-2 font-mono text-[11px]">
            <span className="text-fuchsia-600 dark:text-fuchsia-400">Ceil</span>
            <span className="text-positive">Up</span>
            <span className="text-amber-600 dark:text-amber-400">Ref</span>
            <span className="text-negative">Down</span>
            <span className="text-cyan-600 dark:text-cyan-400">Floor</span>
          </div>
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border border-hairline">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className={tableHeaderRowClass}>
              <th className={tableHeaderCellClass}>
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
                  <th key={col.key} className={`${tableHeaderCellClass} text-right`}>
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
                <td colSpan={10} className="px-4 py-10 text-center text-sm text-fg-muted">
                  No tickers match your current filter.
                </td>
              </tr>
            ) : (
              visibleItems.map((quote) => {
                const tone = getPriceTone(quote);
                const priceClass = TONE_TEXT_CLASS[tone];
                const flash = flashes[quote.symbol];
                const flashBg =
                  flash === "up"
                    ? "bg-positive-subtle"
                    : flash === "down"
                      ? "bg-negative-subtle"
                      : "";
                const isSelected = selectedSymbol === quote.symbol;
                const foreignTone =
                  quote.foreign_net_vol > 0
                    ? "text-positive"
                    : quote.foreign_net_vol < 0
                      ? "text-negative"
                      : "text-fg-muted";

                return (
                  <tr
                    key={quote.symbol}
                    onClick={() => onSelectSymbol(quote.symbol)}
                    className={`${tableRowHoverClass} cursor-pointer ${flashBg} ${
                      isSelected ? "bg-accent-subtle/60" : ""
                    }`}
                  >
                    <td className={tableBodyCellClass}>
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
                        <span className="rounded bg-raised px-1.5 py-0.5 font-mono text-[10px] text-fg-muted">
                          {quote.exchange}
                        </span>
                      </div>
                    </td>
                    <td
                      className={`${tableBodyCellClass} hidden lg:table-cell max-w-[180px] truncate text-xs text-fg-secondary`}
                      title={quote.sector ?? "Unclassified"}
                    >
                      {quote.sector ?? "Unclassified"}
                    </td>
                    <td
                      className={`${tableBodyCellClass} hidden md:table-cell text-right font-mono tabular-nums text-amber-600 dark:text-amber-400`}
                    >
                      {formatVndPrice(quote.ref_price)}
                    </td>
                    <td
                      className={`${tableBodyCellClass} hidden xl:table-cell text-right font-mono text-xs tabular-nums`}
                    >
                      <span className="text-fuchsia-600 dark:text-fuchsia-400">
                        {formatVndPrice(quote.ceiling_price)}
                      </span>
                      <span className="mx-1 text-fg-muted">/</span>
                      <span className="text-cyan-600 dark:text-cyan-400">
                        {formatVndPrice(quote.floor_price)}
                      </span>
                    </td>
                    <td
                      className={`${tableBodyCellClass} text-right font-mono tabular-nums ${priceClass}`}
                    >
                      {formatVndPrice(quote.effective_price)}
                    </td>
                    <td
                      className={`${tableBodyCellClass} text-right font-mono tabular-nums ${priceClass}`}
                    >
                      {formatSignedVnd(quote.change)}
                    </td>
                    <td
                      className={`${tableBodyCellClass} text-right font-mono tabular-nums ${priceClass}`}
                    >
                      {formatSignedChangePct(quote.change_pct, 2)}
                    </td>
                    <td
                      className={`${tableBodyCellClass} text-right font-mono tabular-nums text-fg`}
                    >
                      {formatCompactShares(quote.total_volume)}
                    </td>
                    <td
                      className={`${tableBodyCellClass} text-right font-mono tabular-nums text-fg-secondary`}
                    >
                      {formatCompactVndValue(quote.total_value)}
                    </td>
                    <td
                      className={`${tableBodyCellClass} text-right font-mono tabular-nums ${foreignTone}`}
                    >
                      {formatSignedCompactShares(quote.foreign_net_vol)}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
