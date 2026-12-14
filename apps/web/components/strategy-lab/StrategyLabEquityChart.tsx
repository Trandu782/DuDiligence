"use client";

import { useMemo, useState } from "react";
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
import { InfoTip } from "@/components/InfoTip";
import { Card } from "@/components/ui/Card";
import {
  AXIS_TEXT,
  AXIS_TICK,
  GRID_STROKE,
  formatCompactVnd,
  formatDateTick,
  formatLevel,
  formatSignedPercent,
} from "@/lib/chart-theme";
import type { StrategyLabRunResponse } from "@/lib/strategy-lab/client";
import { STRATEGY_LAB_SECTION_DESCRIPTIONS } from "@/lib/strategy-lab/glossary";
import { formatVndCompact } from "@/lib/strategy-lab/helpers";

import { CONTRIBUTED_CASH_COLOR, getSeriesColor } from "./colors";

type EquityViewMode = "wealth_vnd" | "twr_100";

interface ChartRow {
  date: string;
  [key: string]: string | number | null;
}

export function StrategyLabEquityChart({ result }: { result: StrategyLabRunResponse }) {
  const [mode, setMode] = useState<EquityViewMode>("wealth_vnd");

  const { data, contributedKey } = useMemo(() => {
    const contributedSeries = result.strategies[0]?.cumulative_contributed_vnd ?? [];
    const hasContributed = contributedSeries.length === result.dates.length;
    const rows: ChartRow[] = result.dates.map((date, idx) => {
      const row: ChartRow = { date };
      for (const s of result.strategies) {
        row[s.id] =
          mode === "wealth_vnd"
            ? (s.total_value_vnd[idx] ?? null)
            : (s.twr_growth_100[idx] ?? null);
      }
      for (const b of result.baselines) {
        row[`baseline__${b.id}`] =
          mode === "wealth_vnd"
            ? (b.total_value_vnd[idx] ?? null)
            : (b.twr_growth_100[idx] ?? null);
      }
      if (mode === "wealth_vnd" && hasContributed) {
        row.__contributed = contributedSeries[idx] ?? null;
      }
      return row;
    });
    return {
      data: rows,
      contributedKey: mode === "wealth_vnd" && hasContributed ? "__contributed" : null,
    };
  }, [result, mode]);

  if (data.length === 0) return null;

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="flex items-center text-sm font-medium text-fg">
            {mode === "wealth_vnd" ? "Total Wealth (VND)" : "TWR Growth of 100"}
            <InfoTip text={STRATEGY_LAB_SECTION_DESCRIPTIONS.equity_chart} />
          </h3>
          <p className="text-xs text-fg-muted">
            {mode === "wealth_vnd"
              ? "Ending total wealth (deployed portfolio + reserve cash) vs. benchmark and contributed cash."
              : "Time-weighted growth stripping out deposit timing for fair strategy comparison."}
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-hairline bg-raised p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setMode("wealth_vnd")}
            className={`rounded-md px-3 py-1 font-medium transition-colors ${
              mode === "wealth_vnd"
                ? "bg-surface text-fg shadow-sm"
                : "text-fg-secondary hover:text-fg"
            }`}
          >
            Total Wealth (VND)
          </button>
          <button
            type="button"
            onClick={() => setMode("twr_100")}
            className={`rounded-md px-3 py-1 font-medium transition-colors ${
              mode === "twr_100"
                ? "bg-surface text-fg shadow-sm"
                : "text-fg-secondary hover:text-fg"
            }`}
          >
            TWR Growth of 100
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 text-xs text-fg-secondary">
        {result.strategies.map((s, idx) => (
          <span key={s.id} className="inline-flex items-center gap-1.5">
            <span
              className="inline-block h-2 w-2 rounded-full"
              style={{ backgroundColor: getSeriesColor(idx) }}
            />
            <span>{s.label}</span>
          </span>
        ))}
        {result.baselines.map((b, idx) => (
          <span key={b.id} className="inline-flex items-center gap-1.5 text-fg-muted">
            <span
              className="inline-block h-0.5 w-3 border-t-2 border-dashed"
              style={{ borderColor: getSeriesColor(idx, true) }}
            />
            <span>{b.label}</span>
          </span>
        ))}
        {contributedKey && (
          <span className="inline-flex items-center gap-1.5 text-fg-muted">
            <span
              className="inline-block h-0.5 w-3 border-t-2 border-dashed"
              style={{ borderColor: CONTRIBUTED_CASH_COLOR }}
            />
            <span>Cumulative Contributed Cash ({result.strategies[0]?.label})</span>
          </span>
        )}
      </div>

      <div className="h-[300px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
            <CartesianGrid stroke={GRID_STROKE} strokeDasharray="3 3" vertical={false} />
            <XAxis
              dataKey="date"
              tickFormatter={formatDateTick}
              tick={AXIS_TICK}
              stroke={AXIS_TEXT}
              minTickGap={36}
            />
            <YAxis
              tickFormatter={(v: number) =>
                mode === "wealth_vnd" ? formatCompactVnd(v) : formatLevel(v)
              }
              tick={AXIS_TICK}
              stroke={AXIS_TEXT}
              width={64}
              domain={["auto", "auto"]}
            />
            {mode === "twr_100" && (
              <ReferenceLine y={100} stroke={GRID_STROKE} strokeDasharray="4 4" />
            )}
            <Tooltip
              content={({ active, label, payload }) => {
                if (!active || !payload || payload.length === 0) return null;
                return (
                  <TooltipBox>
                    <p className="font-mono font-medium text-fg">{String(label ?? "")}</p>
                    <ul className="mt-1.5 space-y-1">
                      {payload.map((entry) => {
                        const val = Number(entry.value ?? 0);
                        return (
                          <li
                            key={String(entry.dataKey)}
                            className="flex items-center gap-3 text-xs"
                          >
                            <span className="flex items-center gap-1.5 text-fg-secondary">
                              <span
                                className="inline-block h-2 w-2 rounded-full"
                                style={{ backgroundColor: entry.color ?? "#71717a" }}
                              />
                              {String(entry.name ?? "")}
                            </span>
                            <span className="ml-auto font-mono tabular-nums text-fg">
                              {mode === "wealth_vnd" ? (
                                formatVndCompact(val)
                              ) : (
                                <>
                                  {formatLevel(val)}{" "}
                                  <span className="text-fg-muted">
                                    ({formatSignedPercent(val / 100 - 1)})
                                  </span>
                                </>
                              )}
                            </span>
                          </li>
                        );
                      })}
                    </ul>
                  </TooltipBox>
                );
              }}
            />
            {contributedKey && (
              <Line
                type="stepAfter"
                dataKey={contributedKey}
                name="Cumulative Contributed Cash"
                stroke={CONTRIBUTED_CASH_COLOR}
                strokeWidth={1.5}
                strokeDasharray="5 4"
                dot={false}
                isAnimationActive={false}
              />
            )}
            {result.baselines.map((b, idx) => (
              <Line
                key={b.id}
                type="monotone"
                dataKey={`baseline__${b.id}`}
                name={b.label}
                stroke={getSeriesColor(idx, true)}
                strokeWidth={1.5}
                strokeDasharray="4 4"
                dot={false}
                isAnimationActive={false}
              />
            ))}
            {result.strategies.map((s, idx) => (
              <Line
                key={s.id}
                type="monotone"
                dataKey={s.id}
                name={s.label}
                stroke={getSeriesColor(idx)}
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}
