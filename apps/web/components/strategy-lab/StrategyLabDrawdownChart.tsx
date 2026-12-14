"use client";

import { useMemo } from "react";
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
  formatDateTick,
  formatPercent,
} from "@/lib/chart-theme";
import type { StrategyLabRunResponse } from "@/lib/strategy-lab/client";
import { STRATEGY_LAB_SECTION_DESCRIPTIONS } from "@/lib/strategy-lab/glossary";

import { getSeriesColor } from "./colors";

interface DrawdownRow {
  date: string;
  [key: string]: string | number | null;
}

export function StrategyLabDrawdownChart({ result }: { result: StrategyLabRunResponse }) {
  const data = useMemo(() => {
    return result.dates.map((date, idx) => {
      const row: DrawdownRow = { date };
      for (const s of result.strategies) {
        row[s.id] = s.drawdown[idx] ?? null;
      }
      for (const b of result.baselines) {
        row[`baseline__${b.id}`] = b.drawdown[idx] ?? null;
      }
      return row;
    });
  }, [result]);

  if (data.length === 0) return null;

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="flex items-center text-sm font-medium text-fg">
            TWR Drawdown from Peak
            <InfoTip text={STRATEGY_LAB_SECTION_DESCRIPTIONS.drawdown_chart} />
          </h3>
          <p className="text-xs text-fg-muted">
            0% = at peak · lower = deeper peak-to-trough drop on the time-weighted curve.
          </p>
        </div>
      </div>

      <div className="h-[220px] w-full">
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
              tickFormatter={(v: number) => formatPercent(v)}
              tick={AXIS_TICK}
              stroke={AXIS_TEXT}
              width={54}
              domain={["auto", 0]}
            />
            <ReferenceLine y={0} stroke={GRID_STROKE} />
            <Tooltip
              content={({ active, label, payload }) => {
                if (!active || !payload || payload.length === 0) return null;
                return (
                  <TooltipBox>
                    <p className="font-mono font-medium text-fg">{String(label ?? "")}</p>
                    <ul className="mt-1.5 space-y-1">
                      {payload.map((entry) => (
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
                            {formatPercent(Number(entry.value ?? 0))}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </TooltipBox>
                );
              }}
            />
            {result.baselines.map((b, idx) => (
              <Line
                key={b.id}
                type="monotone"
                dataKey={`baseline__${b.id}`}
                name={b.label}
                stroke={getSeriesColor(idx, true)}
                strokeWidth={1.35}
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
                strokeWidth={1.75}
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
