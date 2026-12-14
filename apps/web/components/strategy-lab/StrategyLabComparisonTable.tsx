"use client";

import { useMemo, useState } from "react";

import { InfoTip } from "@/components/InfoTip";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import {
  tableBodyCellClass,
  tableHeaderCellClass,
  tableHeaderRowClass,
  tableRowHoverClass,
} from "@/components/ui/Field";
import type {
  StrategyLabRunResponse,
  StrategyLabSeriesResponse,
} from "@/lib/strategy-lab/client";
import {
  STRATEGY_LAB_DISCLAIMERS,
  STRATEGY_LAB_METRIC_COLUMNS,
  STRATEGY_LAB_SECTION_DESCRIPTIONS,
  type StrategyLabMetricColumn,
  type StrategyLabMetricKey,
} from "@/lib/strategy-lab/glossary";
import { formatVndCompact } from "@/lib/strategy-lab/helpers";

interface TableRow {
  series: StrategyLabSeriesResponse;
  isBaseline: boolean;
}

function formatMetric(value: number | null | undefined, col: StrategyLabMetricColumn): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  switch (col.format) {
    case "vnd":
      return formatVndCompact(value);
    case "pct":
      return `${(value * 100).toFixed(2)}%`;
    case "signed_pct": {
      const sign = value > 0 ? "+" : "";
      return `${sign}${(value * 100).toFixed(2)}%`;
    }
    case "ratio":
      return value.toFixed(2);
  }
}

export function StrategyLabComparisonTable({ result }: { result: StrategyLabRunResponse }) {
  const [sortKey, setSortKey] = useState<StrategyLabMetricKey>("final_value_vnd");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  function handleSort(key: StrategyLabMetricKey) {
    if (sortKey === key) {
      setSortDir((prev) => (prev === "desc" ? "asc" : "desc"));
    } else {
      setSortKey(key);
      setSortDir("desc");
    }
  }

  const rows = useMemo<TableRow[]>(() => {
    const combined: TableRow[] = [
      ...result.strategies.map((series) => ({ series, isBaseline: false })),
      ...result.baselines.map((series) => ({ series, isBaseline: true })),
    ];
    return combined.sort((a, b) => {
      const av = a.series.metrics[sortKey];
      const bv = b.series.metrics[sortKey];
      if (av === null || av === undefined) return 1;
      if (bv === null || bv === undefined) return -1;
      return sortDir === "desc" ? bv - av : av - bv;
    });
  }, [result, sortKey, sortDir]);

  return (
    <div className="space-y-3">
      <Card className="overflow-hidden p-0">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline px-4 py-3">
          <div>
            <h3 className="flex items-center text-sm font-medium text-fg">
              {STRATEGY_LAB_SECTION_DESCRIPTIONS.comparison_table.title}
              <InfoTip text={STRATEGY_LAB_SECTION_DESCRIPTIONS.comparison_table.tip} />
            </h3>
            <p className="text-xs text-fg-muted">
              {STRATEGY_LAB_SECTION_DESCRIPTIONS.comparison_table.subtitle}
            </p>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className={tableHeaderRowClass}>
                <th className={`${tableHeaderCellClass} sticky left-0 z-10 bg-raised`}>
                  Strategy
                </th>
                {STRATEGY_LAB_METRIC_COLUMNS.map((col) => {
                  const active = sortKey === col.key;
                  return (
                    <th key={col.key} className={`${tableHeaderCellClass} text-right`}>
                      <span className="inline-flex items-center justify-end gap-0.5">
                        <button
                          type="button"
                          onClick={() => handleSort(col.key)}
                          className={`text-right transition-colors hover:text-fg ${
                            active ? "font-semibold text-fg" : ""
                          }`}
                        >
                          <span className="inline-flex items-center gap-1">
                            {col.label}
                            {active && (
                              <span aria-hidden="true" className="text-[10px]">
                                {sortDir === "desc" ? "▼" : "▲"}
                              </span>
                            )}
                          </span>
                          <span className="block text-[10px] font-normal text-fg-muted">
                            {col.sublabel}
                          </span>
                        </button>
                        <InfoTip text={col.tip} />
                      </span>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline">
              {rows.map(({ series, isBaseline }) => {
                const m = series.metrics;
                return (
                  <tr key={`${isBaseline ? "b" : "s"}-${series.id}`} className={tableRowHoverClass}>
                    <td
                      className={`${tableBodyCellClass} sticky left-0 bg-surface font-medium text-fg`}
                    >
                      <span className="inline-flex items-center gap-2">
                        <span>{series.label}</span>
                        {isBaseline && <Badge tone="neutral">Benchmark</Badge>}
                      </span>
                    </td>
                    {STRATEGY_LAB_METRIC_COLUMNS.map((col) => {
                      const val = m[col.key];
                      const isProfit = col.key === "net_profit_vnd" || col.key === "net_profit_pct";
                      const isDrawdown = col.key === "max_drawdown";
                      const colorClass = isDrawdown
                        ? "text-negative"
                        : isProfit && typeof val === "number"
                          ? val > 0
                            ? "text-positive"
                            : val < 0
                              ? "text-negative"
                              : "text-fg"
                          : "text-fg";
                      return (
                        <td
                          key={col.key}
                          className={`${tableBodyCellClass} text-right font-mono tabular-nums ${colorClass}`}
                        >
                          {formatMetric(val, col)}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="space-y-1.5 rounded-lg border border-hairline bg-raised px-4 py-3 text-xs leading-relaxed text-fg-secondary">
        <p>{STRATEGY_LAB_DISCLAIMERS.survivorship}</p>
        <p>{STRATEGY_LAB_DISCLAIMERS.adjustedPrice}</p>
      </div>
    </div>
  );
}
