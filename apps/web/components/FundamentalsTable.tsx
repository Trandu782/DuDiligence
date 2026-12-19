"use client";

import { Fragment, useMemo, useState } from "react";

import {
  tableBodyCellClass,
  tableHeaderCellClass,
  tableHeaderRowClass,
  tableRowHoverClass,
} from "@/components/ui/Field";
import { ChevronDownIcon, ChevronUpIcon } from "@/components/ui/Icons";
import type { FundamentalsComparison, FundamentalsRatio } from "@/lib/api";
import {
  classifyRatio,
  formatPercentileRank,
  formatRatioValue,
  groupByCategory,
  INSUFFICIENT_PEERS_LABEL,
  MIN_PEERS,
  periodTypeShortLabel,
  ratioDisplayValue,
  reportingPeriodLabel,
  TONE_CHIP_CLASS,
  TONE_TEXT_CLASS,
  verdictTone,
} from "@/lib/fundamentals";

import { getRatioDescription } from "@/lib/ratio-descriptions";

import { InfoTip } from "./InfoTip";

function directionHint(direction: string): string {
  if (direction === "higher") return "Higher is better";
  if (direction === "lower") return "Lower is better";
  return "Neutral: neither direction is inherently better";
}

export function FundamentalsTable({
  comparison,
  layout = "page",
}: {
  comparison: FundamentalsComparison;
  layout?: "page" | "drawer";
}) {
  const isDrawer = layout === "drawer";
  const thCell = isDrawer ? "px-3 py-2 whitespace-nowrap" : tableHeaderCellClass;
  const tdCell = isDrawer ? "px-3 py-2.5 whitespace-nowrap" : tableBodyCellClass;
  const [selectedCategory, setSelectedCategory] = useState<string>("all");
  const [expandedRatios, setExpandedRatios] = useState<Set<string>>(() => new Set());
  const ratios = useMemo(() => comparison.ratios ?? [], [comparison.ratios]);

  function toggleRatio(key: string) {
    setExpandedRatios((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }
  const categories = useMemo(() => groupByCategory(ratios), [ratios]);
  const activeCategory =
    selectedCategory === "all" ||
    categories.some((group) => group.category === selectedCategory)
      ? selectedCategory
      : "all";
  const visibleGroups =
    activeCategory === "all"
      ? categories
      : categories.filter((group) => group.category === activeCategory);

  const periodLabel = reportingPeriodLabel(comparison.period, comparison.period_type);
  const periodShort = `${comparison.period} · ${periodTypeShortLabel(comparison.period_type)}`;
  const anyThin = ratios.some((ratio) => (ratio.peers?.n ?? 0) < MIN_PEERS);

  if (ratios.length === 0) {
    return null;
  }

  const periodSub = (
    <span className="block font-mono text-xs font-normal text-fg-muted">{periodShort}</span>
  );

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="flex items-center text-base font-medium text-fg">
          <span>Detail</span>
          <InfoTip text="Compare each ratio with the sector median and the winsorized mean (the mean with the 5th/95th percentiles pulled in so one outlier cannot distort it). The percentile rank says how many peers this ticker beats." />
        </h2>

        {categories.length > 1 && (
          <div
            role="group"
            aria-label="Filter ratios by category"
            className="flex flex-wrap items-center gap-1.5"
          >
            <button
              type="button"
              aria-pressed={activeCategory === "all"}
              onClick={() => setSelectedCategory("all")}
              className={`${
                isDrawer ? "min-h-[28px] md:min-h-[26px] px-2.5" : "min-h-[32px] md:min-h-[28px] px-2.5"
              } rounded-full border text-xs font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                activeCategory === "all"
                  ? "border-accent/35 bg-accent-subtle text-accent-ink"
                  : "border-hairline bg-transparent text-fg-secondary hover:border-strong hover:text-fg"
              }`}
            >
              All ({ratios.length})
            </button>
            {categories.map((group) => {
              const selected = activeCategory === group.category;
              return (
                <button
                  key={group.category}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => setSelectedCategory(group.category)}
                  className={`${
                    isDrawer ? "min-h-[28px] md:min-h-[26px] px-2.5" : "min-h-[32px] md:min-h-[28px] px-2.5"
                  } rounded-full border text-xs font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    selected
                      ? "border-accent/35 bg-accent-subtle text-accent-ink"
                      : "border-hairline bg-transparent text-fg-secondary hover:border-strong hover:text-fg"
                  }`}
                >
                  {group.categoryLabel}
                </button>
              );
            })}
          </div>
        )}
      </div>

      <p className="text-xs text-fg-muted">
        All values are for {periodLabel}. The median is the primary comparison; the
        winsorized mean is shown for reference.
      </p>
      {anyThin && (
        <p className="rounded-lg border border-warn-border bg-warn-subtle px-3 py-2 text-xs text-warn">
          Some ratios have {INSUFFICIENT_PEERS_LABEL}: the ticker&apos;s own value and the
          sector figures are shown, but treat the rank with caution.
        </p>
      )}

      <div className="overflow-x-auto rounded-xl border border-hairline bg-surface">
        <table className="min-w-full text-sm">
          <thead>
            <tr className={tableHeaderRowClass}>
              <th className={`${thCell} sticky left-0 z-10 border-r border-hairline bg-raised`}>
                Ratio
              </th>
              <th className={`${thCell} text-right whitespace-nowrap`}>
                Ticker value
                {periodSub}
              </th>
              <th className={`${thCell} text-right whitespace-nowrap`}>
                Sector median
                {periodSub}
              </th>
              <th className={`${thCell} text-right whitespace-nowrap`}>
                Winsorized mean
                {periodSub}
              </th>
              <th className={`${thCell} text-right whitespace-nowrap`}>
                Percentile rank
                {periodSub}
              </th>
              <th className={`${thCell} text-right whitespace-nowrap`}>N</th>
            </tr>
          </thead>
          <tbody>
            {visibleGroups.map((group) => (
              <FragmentGroup
                key={group.category}
                categoryLabel={group.categoryLabel}
                count={group.ratios.length}
                showHeader={activeCategory === "all"}
                ratios={group.ratios}
                expandedRatios={expandedRatios}
                onToggleRatio={toggleRatio}
                tdCell={tdCell}
                isDrawer={isDrawer}
              />
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function FragmentGroup({
  categoryLabel,
  count,
  showHeader,
  ratios,
  expandedRatios,
  onToggleRatio,
  tdCell,
  isDrawer,
}: {
  categoryLabel: string;
  count: number;
  showHeader: boolean;
  ratios: FundamentalsRatio[];
  expandedRatios: Set<string>;
  onToggleRatio: (key: string) => void;
  tdCell: string;
  isDrawer: boolean;
}) {
  return (
    <>
      {showHeader && (
        <tr className="border-y border-hairline bg-raised/60">
          <th
            colSpan={6}
            scope="colgroup"
            className={`${isDrawer ? "px-3 py-2" : "px-4 py-2"} text-left text-xs font-medium text-fg-secondary`}
          >
            <div className="flex items-center justify-between gap-2">
              <span>{categoryLabel}</span>
              <span className="font-mono tabular-nums text-fg-muted">{count}</span>
            </div>
          </th>
        </tr>
      )}
      {ratios.map((ratio) => {
        const peers = ratio.peers;
        const n = peers?.n ?? 0;
        const thin = n < MIN_PEERS;
        const verdict = classifyRatio(ratio);
        const tone = verdictTone(verdict);
        const valueTone =
          verdict === "neutral" && !ratio.not_meaningful && ratio.value !== null
            ? "text-fg"
            : TONE_TEXT_CLASS[tone];
        const description = getRatioDescription(ratio.ratio);
        const isExpanded = description !== null && expandedRatios.has(ratio.ratio);
        const descRowId = `ratio-desc-${ratio.ratio}`;
        return (
          <Fragment key={ratio.ratio}>
            <tr className={`group ${tableRowHoverClass}`}>
              <td
                className={`${tdCell} sticky left-0 z-10 border-r border-hairline bg-surface whitespace-nowrap transition-colors duration-150 ease-unslop group-hover:bg-raised`}
              >
                {description ? (
                  <button
                    type="button"
                    aria-expanded={isExpanded}
                    aria-controls={descRowId}
                    onClick={() => onToggleRatio(ratio.ratio)}
                    className="inline-flex items-center gap-1.5 rounded-sm font-medium text-fg transition-colors duration-150 ease-unslop hover:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    <span>{ratio.label}</span>
                    {isExpanded ? (
                      <ChevronUpIcon size={13} className="text-fg-muted" />
                    ) : (
                      <ChevronDownIcon size={13} className="text-fg-muted" />
                    )}
                  </button>
                ) : (
                  <span className="font-medium text-fg">{ratio.label}</span>
                )}
                <InfoTip text={directionHint(ratio.direction)} />
              </td>
              <td
                className={`${tdCell} text-right font-mono font-medium tabular-nums whitespace-nowrap ${valueTone}`}
              >
                {ratioDisplayValue(ratio)}
              </td>
              <td
                className={`${tdCell} text-right font-mono tabular-nums whitespace-nowrap text-fg-secondary`}
              >
                {formatRatioValue(peers?.median, ratio.is_percentage, 1, ratio.unit)}
              </td>
              <td
                className={`${tdCell} text-right font-mono tabular-nums whitespace-nowrap text-fg-secondary`}
              >
                {formatRatioValue(peers?.winsorized_mean, ratio.is_percentage, 1, ratio.unit)}
              </td>
              <td
                className={`${tdCell} text-right font-mono tabular-nums whitespace-nowrap text-fg-secondary`}
              >
                {formatPercentileRank(peers?.percentile_rank)}
              </td>
              <td
                className={`${tdCell} text-right font-mono tabular-nums whitespace-nowrap text-fg`}
              >
                <span>{n}</span>
                {thin && (
                  <span
                    title={INSUFFICIENT_PEERS_LABEL}
                    className={`ml-2 rounded-md px-2 py-0.5 text-xs ${TONE_CHIP_CLASS.warn}`}
                  >
                    N &lt; 5
                  </span>
                )}
              </td>
            </tr>
            {isExpanded && description && (
              <tr id={descRowId} className="border-b border-hairline bg-raised/40">
                <td
                  colSpan={6}
                  className={`${isDrawer ? "px-3 py-2.5" : "px-4 py-3"} text-xs leading-5 text-fg-secondary`}
                >
                  <p>{description.summary}</p>
                  <p className="mt-1 text-fg-muted">
                    <span className="font-medium text-fg">How to read it:</span>{" "}
                    {description.howToRead}
                  </p>
                </td>
              </tr>
            )}
          </Fragment>
        );
      })}
    </>
  );
}
