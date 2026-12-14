"use client";

import { memo } from "react";

import { Card } from "@/components/ui/Card";
import {
  formatCompactVndValue,
  formatSignedChangePct,
  type SectorSummaryItem,
} from "@/lib/intraday";

export const IntradaySectorStrip = memo(function IntradaySectorStrip({
  sectors,
  selectedSector,
  onSelectSector,
}: {
  sectors: readonly SectorSummaryItem[];
  selectedSector: string | null;
  onSelectSector: (sector: string | null) => void;
}) {
  if (sectors.length === 0) {
    return null;
  }

  return (
    <Card compact className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-xs font-medium uppercase tracking-wider text-fg-secondary">
            Sector Intraday Strip
          </h2>
          <span className="text-xs text-fg-muted">Click a sector to filter the board</span>
        </div>
        {selectedSector && (
          <button
            type="button"
            onClick={() => onSelectSector(null)}
            className="text-xs font-medium text-accent-ink hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent rounded"
          >
            Clear filter ({selectedSector})
          </button>
        )}
      </div>

      <div className="flex gap-2 overflow-x-auto pb-1">
        {sectors.map((item) => {
          const active = selectedSector?.toLowerCase() === item.sector.toLowerCase();
          const changeTone =
            item.avg_change_pct > 0
              ? "text-positive"
              : item.avg_change_pct < 0
                ? "text-negative"
                : "text-amber-600 dark:text-amber-400";

          return (
            <button
              key={item.sector}
              type="button"
              aria-pressed={active}
              onClick={() => onSelectSector(active ? null : item.sector)}
              className={`flex min-w-[155px] shrink-0 flex-col justify-between rounded-lg border px-3 py-2 text-left transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                active
                  ? "border-accent bg-accent-subtle"
                  : "border-hairline bg-raised/50 hover:border-strong hover:bg-raised"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-xs font-medium text-fg">{item.sector}</span>
                <span className={`font-mono text-xs font-medium tabular-nums ${changeTone}`}>
                  {formatSignedChangePct(item.avg_change_pct, 2)}
                </span>
              </div>
              <div className="mt-1.5 flex items-center justify-between gap-2 font-mono text-[11px] tabular-nums text-fg-muted">
                <span>
                  <span className="text-positive">{item.advancers}</span>/
                  <span className="text-negative">{item.decliners}</span>
                </span>
                <span>{formatCompactVndValue(item.total_value)}</span>
              </div>
            </button>
          );
        })}
      </div>
    </Card>
  );
});
