"use client";

import { Fragment, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { TooltipBox } from "@/components/charts/TooltipBox";
import { Card } from "@/components/ui/Card";
import {
  tableBodyCellClass,
  tableHeaderCellClass,
  tableHeaderRowClass,
} from "@/components/ui/Field";
import type { FinancialStatementsResponse } from "@/lib/api";
import { AXIS_TICK, CHART_COLORS, GRID_STROKE } from "@/lib/chart-theme";
import {
  defaultChartItemKey,
  extractStatementChartSeries,
  formatBillionVnd,
  formatGrowthSubvalue,
  groupLineItemsBySection,
  type StatementChartPoint,
} from "@/lib/statements";

import { InfoTip } from "./InfoTip";

function StatementBarTooltip({
  active,
  payload,
  labelEn,
}: {
  active?: boolean;
  payload?: Array<{ payload?: StatementChartPoint }>;
  labelEn: string;
}) {
  const point = payload?.[0]?.payload;
  if (!active || !point) return null;
  const yoyText = formatGrowthSubvalue(point.yoy, "YoY");
  const qoqText = formatGrowthSubvalue(point.qoq, "QoQ");
  return (
    <TooltipBox>
      <p className="font-mono font-medium text-fg">{point.label}</p>
      <p className="mt-0.5 text-[11px] text-fg-secondary">{labelEn}</p>
      <p className="mt-1 font-mono tabular-nums text-fg">
        {formatBillionVnd(point.value)} Billion VND
      </p>
      {(yoyText || qoqText) && (
        <p className="mt-0.5 font-mono text-[11px] text-fg-muted">
          {[yoyText, qoqText].filter(Boolean).join(" · ")}
        </p>
      )}
    </TooltipBox>
  );
}

function growthToneClass(val: number): string {
  if (val > 0) return "text-positive";
  if (val < 0) return "text-negative";
  return "text-fg-muted";
}

export function FinancialStatementsPanel({
  data,
  layout = "page",
}: {
  data: FinancialStatementsResponse;
  layout?: "page" | "drawer";
}) {
  const isDrawer = layout === "drawer";
  const companyName = data.company_name?.trim() || null;
  const thCell = isDrawer ? "px-3 py-2 whitespace-nowrap" : tableHeaderCellClass;
  const tdCell = isDrawer ? "px-3 py-2 whitespace-nowrap" : tableBodyCellClass;

  const lineItems = useMemo(() => data.line_items ?? [], [data.line_items]);
  const periods = useMemo(() => data.periods ?? [], [data.periods]);
  const sections = useMemo(() => groupLineItemsBySection(lineItems), [lineItems]);
  const defaultKey = useMemo(
    () => defaultChartItemKey(data.statement_type, lineItems),
    [data.statement_type, lineItems],
  );

  const [selectedKey, setSelectedKey] = useState<string | null>(defaultKey);
  const activeKey =
    selectedKey && lineItems.some((item) => item.key === selectedKey)
      ? selectedKey
      : defaultKey;
  const activeSpec = lineItems.find((item) => item.key === activeKey) ?? lineItems[0];

  const chartSeries = useMemo(
    () => extractStatementChartSeries(data, activeKey),
    [data, activeKey],
  );
  const hasPlottableData = chartSeries.some(
    (point) => point.value !== null && Number.isFinite(point.value),
  );

  return (
    <div className={isDrawer ? "space-y-5" : "space-y-6"}>
      <dl
        className={
          isDrawer
            ? "grid grid-cols-2 gap-x-4 gap-y-2.5 rounded-xl border border-hairline bg-raised/50 p-3.5 text-xs text-fg-secondary sm:grid-cols-3"
            : "grid gap-3 rounded-xl border border-hairline bg-raised/50 p-4 text-xs text-fg-secondary sm:grid-cols-2 lg:grid-cols-5"
        }
      >
        <div className="min-w-0">
          <dt className="font-medium text-fg">Ticker</dt>
          <dd className="mt-0.5 min-w-0">
            <span className="block break-words font-mono">
              <span className="font-medium text-fg">{data.symbol}</span> &middot;{" "}
              {data.sector ?? "unknown sector"}
            </span>
            {companyName && (
              <span
                className={`mt-0.5 block text-fg-secondary ${
                  isDrawer ? "truncate" : "line-clamp-2 break-words"
                }`}
                title={companyName}
              >
                {companyName}
              </span>
            )}
          </dd>
        </div>
        <div className="min-w-0">
          <dt className="font-medium text-fg">Template</dt>
          <dd className="mt-0.5 break-words">
            {data.template_group === "bank" ? "Bank" : "Non-Bank"}
          </dd>
        </div>
        <div className="min-w-0">
          <dt className="font-medium text-fg">Unit</dt>
          <dd className="mt-0.5 break-words">Billion VND</dd>
        </div>
        <div className="min-w-0">
          <dt className="font-medium text-fg">Provider</dt>
          <dd className="mt-0.5 break-words font-mono">{data.provider ?? "tcbs"}</dd>
        </div>
        <div className="min-w-0">
          <dt className="font-medium text-fg">Data as of</dt>
          <dd className="mt-0.5 break-words font-mono tabular-nums">
            {data.data_as_of ?? "unknown"}
          </dd>
        </div>
      </dl>

      {activeSpec && hasPlottableData && (
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-medium text-fg">
                {activeSpec.label_en}
                <InfoTip text={`${activeSpec.label_vi} — click any table row below to plot its historical trend.`} />
              </h3>
              <p className="text-xs text-fg-muted">
                Billion VND · click any row in the table to switch series
              </p>
            </div>
            <span className="font-mono text-xs text-fg-muted">
              {periods[0]?.label} &ndash; {periods[periods.length - 1]?.label}
            </span>
          </div>
          <div
            role="img"
            aria-label={`${activeSpec.label_en} across ${periods.length} reporting periods in Billion VND.`}
          >
            <ResponsiveContainer width="100%" height={200}>
              <BarChart
                data={chartSeries}
                margin={{ top: 8, right: 12, bottom: 4, left: 4 }}
              >
                <CartesianGrid vertical={false} stroke={GRID_STROKE} strokeDasharray="3 3" />
                <XAxis dataKey="label" tick={AXIS_TICK} />
                <YAxis
                  tick={AXIS_TICK}
                  width={64}
                  tickFormatter={(val: number) =>
                    Math.abs(val) >= 1000
                      ? `${(val / 1000).toFixed(0)}k`
                      : String(Math.round(val))
                  }
                />
                <Tooltip
                  content={<StatementBarTooltip labelEn={activeSpec.label_en} />}
                  cursor={{ fill: "rgba(133,133,139,0.08)" }}
                />
                <ReferenceLine y={0} stroke={GRID_STROKE} />
                <Bar dataKey="value" isAnimationActive={false} radius={[4, 4, 0, 0]}>
                  {chartSeries.map((entry) => (
                    <Cell
                      key={entry.period}
                      fill={
                        (entry.value ?? 0) >= 0
                          ? CHART_COLORS.minVariance
                          : CHART_COLORS.drawdown
                      }
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
      )}

      <div className="overflow-x-auto rounded-xl border border-hairline bg-surface">
        <table className="min-w-full border-collapse text-sm">
          <thead>
            <tr className={tableHeaderRowClass}>
              <th className={`${thCell} sticky left-0 z-10 border-r border-hairline bg-raised`}>
                Line item
              </th>
              {periods.map((col) => (
                <th key={col.period} className={`${thCell} text-right font-mono`}>
                  {col.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sections.map((group) => (
              <Fragment key={group.section}>
                <tr className="border-b border-hairline bg-raised/60">
                  <th
                    colSpan={periods.length + 1}
                    scope="colgroup"
                    className="px-4 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wide text-fg-secondary"
                  >
                    {group.section}
                  </th>
                </tr>
                {group.items.map((spec) => {
                  const isActive = spec.key === activeKey;
                  const rowBg = isActive
                    ? "bg-accent-subtle"
                    : spec.is_subtotal
                      ? "bg-raised/40"
                      : "bg-surface";
                  return (
                    <tr
                      key={spec.key}
                      onClick={() => setSelectedKey(spec.key)}
                      className={`cursor-pointer border-b border-hairline last:border-b-0 transition-colors duration-150 ease-unslop hover:bg-raised/60 ${
                        isActive ? "bg-accent-subtle" : spec.is_subtotal ? "bg-raised/40" : ""
                      }`}
                    >
                      <td
                        className={`${tdCell} sticky left-0 z-10 border-r border-hairline ${rowBg} ${
                          spec.is_subtotal ? "font-semibold text-fg" : "text-fg-secondary"
                        }`}
                      >
                        <div className="flex items-center gap-1">
                          {isActive && (
                            <span
                              className="inline-block h-3 w-1 rounded-full bg-accent"
                              aria-hidden="true"
                            />
                          )}
                          <span>{spec.label_en}</span>
                          <InfoTip text={spec.label_vi} />
                        </div>
                      </td>
                      {periods.map((col) => {
                        const rawVal = col.values?.[spec.key] ?? null;
                        const yoyVal = col.yoy?.[spec.key] ?? null;
                        const qoqVal = col.qoq?.[spec.key] ?? null;
                        const yoyStr = formatGrowthSubvalue(yoyVal, "YoY");
                        const qoqStr =
                          data.period_type === "quarter"
                            ? formatGrowthSubvalue(qoqVal, "QoQ")
                            : null;
                        return (
                          <td
                            key={`${spec.key}-${col.period}`}
                            className={`${tdCell} text-right align-top font-mono tabular-nums ${
                              spec.is_subtotal ? "font-semibold text-fg" : "text-fg"
                            }`}
                          >
                            <div>{formatBillionVnd(rawVal)}</div>
                            {(yoyStr || qoqStr) && (
                              <div className="mt-0.5 space-y-0.5 text-[11px] font-normal">
                                {yoyStr && yoyVal !== null && (
                                  <div className={growthToneClass(yoyVal)}>{yoyStr}</div>
                                )}
                                {qoqStr && qoqVal !== null && (
                                  <div className={growthToneClass(qoqVal)}>{qoqStr}</div>
                                )}
                              </div>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
