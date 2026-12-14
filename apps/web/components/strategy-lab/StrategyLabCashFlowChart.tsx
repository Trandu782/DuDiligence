"use client";

import { useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceDot,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { TooltipBox } from "@/components/charts/TooltipBox";
import { InfoTip } from "@/components/InfoTip";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { selectClass } from "@/components/ui/Field";
import {
  AXIS_TEXT,
  AXIS_TICK,
  CHART_COLORS,
  GRID_STROKE,
  formatCompactVnd,
  formatDateTick,
} from "@/lib/chart-theme";
import type { StrategyLabRunResponse } from "@/lib/strategy-lab/client";
import { STRATEGY_LAB_SECTION_DESCRIPTIONS } from "@/lib/strategy-lab/glossary";
import { formatVndCompact } from "@/lib/strategy-lab/helpers";

export function StrategyLabCashFlowChart({ result }: { result: StrategyLabRunResponse }) {
  const [selectedId, setSelectedId] = useState<string>(
    () => result.strategies[0]?.id ?? "",
  );

  const strategy = useMemo(() => {
    return (
      result.strategies.find((s) => s.id === selectedId) ?? result.strategies[0] ?? null
    );
  }, [result.strategies, selectedId]);

  const { data, highlights } = useMemo(() => {
    if (!strategy) return { data: [], highlights: [] };

    const indexByDate = new Map<string, number>();
    const rows = strategy.dates.map((date, idx) => {
      indexByDate.set(date, idx);
      return {
        date,
        equity: strategy.invested_equity_vnd[idx] ?? 0,
        residual: strategy.residual_cash_vnd[idx] ?? 0,
        reserve: strategy.reserve_cash_vnd[idx] ?? 0,
        total: strategy.total_value_vnd[idx] ?? 0,
      };
    });

    const events = (strategy.cash_flows ?? [])
      .filter((ev) => {
        const text = `${ev.kind} ${ev.note}`.toLowerCase();
        return text.includes("dip") || text.includes("trend") || text.includes("filter");
      })
      .map((ev) => {
        const idx = indexByDate.get(ev.date);
        const row = idx !== undefined ? rows[idx] : undefined;
        return row
          ? {
              date: ev.date,
              y: row.equity,
              kind: ev.kind,
              note: ev.note,
              amount_vnd: ev.amount_vnd,
              isTrend: `${ev.kind} ${ev.note}`.toLowerCase().includes("trend"),
            }
          : null;
      })
      .filter((item): item is NonNullable<typeof item> => item !== null);

    return { data: rows, highlights: events };
  }, [strategy]);

  if (!strategy || data.length === 0) return null;

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="flex items-center text-sm font-medium text-fg">
            Deployed Equity vs. Cash Reserves
            <InfoTip text={STRATEGY_LAB_SECTION_DESCRIPTIONS.cash_flow_chart} />
          </h3>
          <p className="text-xs text-fg-muted">
            Tracks equity holdings, unspent lot-rounding/trend-filter residual cash, and undeployed
            reserve cash over time.
          </p>
        </div>
        <select
          aria-label="Inspect strategy cash flow"
          className={selectClass}
          value={strategy.id}
          onChange={(e) => setSelectedId(e.target.value)}
        >
          {result.strategies.map((s) => (
            <option key={s.id} value={s.id}>
              {s.label}
            </option>
          ))}
        </select>
      </div>

      <div className="flex flex-wrap items-center gap-3 text-xs text-fg-secondary">
        <span className="inline-flex items-center gap-1.5">
          <span
            className="inline-block h-2.5 w-2.5 rounded-sm"
            style={{ backgroundColor: CHART_COLORS.selected }}
          />
          Deployed Equity
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span
            className="inline-block h-2.5 w-2.5 rounded-sm"
            style={{ backgroundColor: CHART_COLORS.tangency }}
          />
          Residual Cash (Lot / Trend Exit)
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span
            className="inline-block h-2.5 w-2.5 rounded-sm"
            style={{ backgroundColor: CHART_COLORS.cloud }}
          />
          Reserve Cash (Undeployed)
        </span>
        {highlights.length > 0 && (
          <Badge tone="warn">
            {highlights.length} dip-buy / trend-filter event{highlights.length === 1 ? "" : "s"}
          </Badge>
        )}
      </div>

      <div className="h-[240px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
            <CartesianGrid stroke={GRID_STROKE} strokeDasharray="3 3" vertical={false} />
            <XAxis
              dataKey="date"
              tickFormatter={formatDateTick}
              tick={AXIS_TICK}
              stroke={AXIS_TEXT}
              minTickGap={36}
            />
            <YAxis
              tickFormatter={(v: number) => formatCompactVnd(v)}
              tick={AXIS_TICK}
              stroke={AXIS_TEXT}
              width={64}
            />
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
                            {formatVndCompact(Number(entry.value ?? 0))}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </TooltipBox>
                );
              }}
            />
            <Area
              type="monotone"
              dataKey="equity"
              name="Deployed Equity"
              stackId="1"
              stroke={CHART_COLORS.selected}
              fill={CHART_COLORS.selected}
              fillOpacity={0.35}
              isAnimationActive={false}
            />
            <Area
              type="monotone"
              dataKey="residual"
              name="Residual Cash"
              stackId="1"
              stroke={CHART_COLORS.tangency}
              fill={CHART_COLORS.tangency}
              fillOpacity={0.35}
              isAnimationActive={false}
            />
            <Area
              type="monotone"
              dataKey="reserve"
              name="Reserve Cash"
              stackId="1"
              stroke={CHART_COLORS.cloud}
              fill={CHART_COLORS.cloud}
              fillOpacity={0.28}
              isAnimationActive={false}
            />
            {highlights.slice(0, 24).map((ev, idx) => (
              <ReferenceDot
                key={`${ev.date}-${idx}`}
                x={ev.date}
                y={ev.y}
                r={4}
                fill={ev.isTrend ? CHART_COLORS.drawdown : CHART_COLORS.minVariance}
                stroke="#ffffff"
                strokeWidth={1}
              />
            ))}
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}
