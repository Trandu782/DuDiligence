"use client";

import { memo, useEffect, useMemo, useState } from "react";

import { Card } from "@/components/ui/Card";
import {
  CANONICAL_INDEX_CODES,
  DEFAULT_VISIBLE_INDICES,
  formatCompactShares,
  formatCompactVndValue,
  formatIndexPoints,
  formatSignedChangePct,
  formatSignedIndexPoints,
  sanitizeVisibleIndices,
  type IntradayIndexQuote,
  type QuoteFlashDirection,
} from "@/lib/intraday";

const STORAGE_KEY = "vnopt:intraday:visible_indices";
const CANONICAL_INDEX_SET = new Set<string>(CANONICAL_INDEX_CODES);

function getIndexToneClass(change: number): string {
  if (change > 0) return "text-positive";
  if (change < 0) return "text-negative";
  return "text-amber-600 dark:text-amber-400";
}

function getGridClass(count: number): string {
  if (count <= 1) return "grid-cols-1 sm:grid-cols-2";
  if (count === 2) return "grid-cols-1 sm:grid-cols-2";
  if (count === 3) return "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3";
  return "grid-cols-1 sm:grid-cols-2 xl:grid-cols-4";
}

export const IntradayIndicesStrip = memo(function IntradayIndicesStrip({
  indices,
  flashes,
}: {
  indices: readonly IntradayIndexQuote[];
  flashes: Readonly<Record<string, QuoteFlashDirection>>;
}) {
  const [visibleCodes, setVisibleCodes] = useState<string[]>([...DEFAULT_VISIBLE_INDICES]);

  // Hydrate persisted selection after mount to keep SSR and initial client render identical.
  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed: unknown = JSON.parse(raw);
        setVisibleCodes(sanitizeVisibleIndices(parsed));
      }
    } catch {
      // Ignore malformed localStorage payloads and keep default selection.
    }
  }, []);

  const activeIndices = useMemo(
    () => indices.filter((item) => CANONICAL_INDEX_SET.has(item.code)),
    [indices],
  );

  const visibleIndices = useMemo(() => {
    const selected = new Set(visibleCodes);
    return activeIndices.filter((item) => selected.has(item.code));
  }, [activeIndices, visibleCodes]);

  if (activeIndices.length === 0) {
    return null;
  }

  function handleToggle(code: string) {
    setVisibleCodes((prev) => {
      const has = prev.includes(code);
      if (has && prev.length <= 1) {
        return prev;
      }
      const next = has
        ? prev.filter((item) => item !== code)
        : sanitizeVisibleIndices([...prev, code]);
      try {
        if (typeof window !== "undefined") {
          window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
        }
      } catch {
        // Ignore storage quota/access errors.
      }
      return next;
    });
  }

  return (
    <Card compact className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-xs font-medium uppercase tracking-wider text-fg-secondary">
            Market Benchmarks
          </h2>
          <span className="text-xs text-fg-muted">Select indices to display</span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Visible benchmark indices">
          {activeIndices.map((idx) => {
            const active = visibleCodes.includes(idx.code);
            const isLastSelected = active && visibleCodes.length <= 1;
            return (
              <button
                key={idx.code}
                type="button"
                aria-pressed={active}
                disabled={isLastSelected}
                onClick={() => handleToggle(idx.code)}
                className={`rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed ${
                  active
                    ? "border-accent bg-accent-subtle text-accent-ink"
                    : "border-hairline bg-raised/50 text-fg-muted hover:border-strong hover:text-fg"
                }`}
              >
                {idx.name}
              </button>
            );
          })}
        </div>
      </div>

      <div className={`grid gap-3 ${getGridClass(visibleIndices.length)}`}>
        {visibleIndices.map((idx) => {
          const tone = getIndexToneClass(idx.change);
          const flash = flashes[idx.code];
          const flashBg =
            flash === "up"
              ? "bg-positive-subtle border-positive/40"
              : flash === "down"
                ? "bg-negative-subtle border-negative/40"
                : "bg-raised/40 border-hairline";

          return (
            <div
              key={idx.code}
              className={`rounded-lg border px-3.5 py-2.5 transition-colors duration-300 ease-unslop ${flashBg}`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <span className="text-xs font-medium text-fg">{idx.name}</span>
                  <span className="rounded bg-surface px-1.5 py-0.5 font-mono text-[10px] text-fg-muted">
                    {idx.exchange}
                  </span>
                </div>
                <span className="font-mono text-[10px] text-fg-muted">{idx.code}</span>
              </div>

              <div className="mt-1.5 flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5">
                <span className={`font-mono text-lg font-semibold tabular-nums ${tone}`}>
                  {formatIndexPoints(idx.value)}
                </span>
                <span className={`font-mono text-xs font-medium tabular-nums ${tone}`}>
                  {formatSignedIndexPoints(idx.change)} ({formatSignedChangePct(idx.change_pct, 2)})
                </span>
              </div>

              <div className="mt-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-hairline/70 pt-1.5 font-mono text-[11px] tabular-nums text-fg-muted">
                <span>
                  H <span className="text-fg-secondary">{formatIndexPoints(idx.high)}</span>
                  <span className="mx-1">/</span>
                  L <span className="text-fg-secondary">{formatIndexPoints(idx.low)}</span>
                </span>
                {(idx.total_value > 0 || idx.total_volume > 0) && (
                  <span>
                    {idx.total_value > 0 ? `${formatCompactVndValue(idx.total_value)} VND` : ""}
                    {idx.total_value > 0 && idx.total_volume > 0 ? " · " : ""}
                    {idx.total_volume > 0 ? `${formatCompactShares(idx.total_volume)} shs` : ""}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
});
