"use client";

import { useEffect, useState } from "react";

import { Card } from "@/components/ui/Card";
import { selectClass } from "@/components/ui/Field";
import {
  fetchFinancialStatements,
  type FinancialStatementsResponse,
  type StatementPeriodType,
  type StatementType,
} from "@/lib/api";
import { useAppStore } from "@/lib/app-store-context";
import {
  DEFAULT_STATEMENT_LIMIT,
  STATEMENT_LIMIT_OPTIONS,
  STATEMENT_TAB_OPTIONS,
  statementsViewState,
} from "@/lib/statements";

import { FinancialStatementsPanel } from "./FinancialStatementsPanel";

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function FinancialStatementsDetail({
  symbol,
  layout = "page",
}: {
  symbol: string | null;
  layout?: "page" | "drawer";
}) {
  const isDrawer = layout === "drawer";
  const { dbBackend } = useAppStore();

  const [statementType, setStatementType] =
    useState<StatementType>("income_statement");
  const [periodType, setPeriodType] = useState<StatementPeriodType>("annual");
  const [limitByMode, setLimitByMode] = useState<
    Record<StatementPeriodType, number>
  >(DEFAULT_STATEMENT_LIMIT);
  const [data, setData] = useState<FinancialStatementsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const activeLimit = limitByMode[periodType] ?? DEFAULT_STATEMENT_LIMIT[periodType];
  const limitChoices = STATEMENT_LIMIT_OPTIONS[periodType];

  useEffect(() => {
    if (!symbol) {
      setData(null);
      setError(null);
      setLoading(false);
      return;
    }

    let active = true;
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    fetchFinancialStatements(
      symbol,
      {
        statement_type: statementType,
        period_type: periodType,
        limit: activeLimit,
      },
      controller.signal,
    )
      .then((payload) => {
        if (active && !controller.signal.aborted) {
          setData(payload);
        }
      })
      .catch((err: unknown) => {
        if (!active || controller.signal.aborted) return;
        if (err instanceof Error && err.name === "AbortError") return;
        setData(null);
        setError(err);
      })
      .finally(() => {
        if (active && !controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [symbol, statementType, periodType, activeLimit, dbBackend]);

  if (!symbol) {
    return (
      <p className="rounded-xl border border-dashed border-strong p-6 text-sm text-fg-muted">
        Search for a ticker above to view its annual and quarterly financial statements.
      </p>
    );
  }

  const sameSymbolData =
    data && data.symbol.toUpperCase() === symbol.trim().toUpperCase() ? data : null;
  const availableTypes = new Set(sameSymbolData?.available_period_types ?? []);

  const controlsBar = (
    <Card className={isDrawer ? "space-y-3 p-3.5" : "space-y-3 p-4"}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="group"
          aria-label="Financial statement type"
          className="inline-flex flex-wrap items-center gap-0.5 rounded-full border border-hairline bg-raised/70 p-0.5"
        >
          {STATEMENT_TAB_OPTIONS.map((tab) => {
            const active = tab.id === statementType;
            return (
              <button
                key={tab.id}
                type="button"
                aria-pressed={active}
                onClick={() => setStatementType(tab.id)}
                className={`${
                  isDrawer
                    ? "min-h-[28px] md:min-h-[26px] px-2.5"
                    : "min-h-[32px] md:min-h-[28px] px-3"
                } rounded-full text-xs font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                  active
                    ? "border border-hairline bg-surface text-fg shadow-sm"
                    : "border border-transparent text-fg-secondary hover:text-fg"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div
            role="group"
            aria-label="Statement period mode"
            className="flex flex-wrap items-center gap-1.5"
          >
            {(
              [
                { id: "annual" as const, label: "Annual" },
                { id: "quarter" as const, label: "Quarterly" },
              ] as const
            ).map((mode) => {
              const active = mode.id === periodType;
              const enabled =
                availableTypes.size === 0 || availableTypes.has(mode.id) || active;
              return (
                <button
                  key={mode.id}
                  type="button"
                  disabled={!enabled}
                  aria-pressed={active}
                  onClick={() => setPeriodType(mode.id)}
                  className={`${
                    isDrawer ? "min-h-[34px] md:min-h-[30px] px-2.5" : "min-h-[36px] px-3"
                  } rounded-md border py-1 text-xs font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    active
                      ? "border-accent bg-accent text-white"
                      : enabled
                        ? "border-strong bg-raised text-fg-secondary hover:bg-surface hover:text-fg"
                        : "cursor-not-allowed border-hairline bg-raised text-fg-muted opacity-50"
                  }`}
                >
                  {mode.label}
                </button>
              );
            })}
          </div>

          <label className="flex items-center gap-2 text-xs">
            <span className="whitespace-nowrap font-medium text-fg-secondary">
              Periods
            </span>
            <select
              aria-label="Number of periods"
              value={activeLimit}
              onChange={(event) => {
                const nextLimit = Number(event.target.value);
                setLimitByMode((prev) => ({
                  ...prev,
                  [periodType]: nextLimit,
                }));
              }}
              className={`${selectClass} ${isDrawer ? "md:h-8" : ""}`}
            >
              {limitChoices.map((count) => (
                <option key={count} value={count}>
                  {count} {periodType === "annual" ? "years" : "quarters"}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>
    </Card>
  );

  const state = statementsViewState({ loading, error, data: sameSymbolData });

  if (state === "loading") {
    return (
      <div className="space-y-4">
        {controlsBar}
        <Card className="text-sm text-fg-muted">
          Loading <span className="font-mono font-medium text-fg">{symbol}</span> financial
          statements&hellip;
        </Card>
      </div>
    );
  }
  if (state === "no_statements") {
    return (
      <div className="space-y-4">
        {controlsBar}
        <Card className="text-sm text-fg-secondary">
          No financial statements loaded for{" "}
          <span className="font-mono font-medium text-fg">{symbol.toUpperCase()}</span> yet.
          Run the TCBS fundamentals refresh workflow to populate{" "}
          <span className="font-mono">v2_financial_statements</span>.
        </Card>
      </div>
    );
  }
  if (state === "unavailable") {
    return (
      <div className="space-y-4">
        {controlsBar}
        <p className="rounded-lg border border-warn-border bg-warn-subtle p-4 text-sm text-warn">
          Financial statements data is unavailable on the active backend.
        </p>
      </div>
    );
  }
  if (state === "error") {
    return (
      <div className="space-y-4">
        {controlsBar}
        <p className="rounded-lg border border-negative/25 bg-negative-subtle p-4 text-sm text-negative">
          {message(error)}
        </p>
      </div>
    );
  }
  if (state === "empty" || sameSymbolData === null) {
    return (
      <div className="space-y-4">
        {controlsBar}
        <Card className="text-sm text-fg-muted">
          No{" "}
          {periodType === "annual" ? "annual" : "quarterly"}{" "}
          {STATEMENT_TAB_OPTIONS.find((t) => t.id === statementType)?.label.toLowerCase()}{" "}
          rows are stored for{" "}
          <span className="font-mono font-medium text-fg">{symbol.toUpperCase()}</span>.
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {controlsBar}
      <FinancialStatementsPanel data={sameSymbolData} layout={layout} />
    </div>
  );
}
