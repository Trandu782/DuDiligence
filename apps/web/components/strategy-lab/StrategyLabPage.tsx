"use client";

import { useEffect, useMemo, useState } from "react";

import { InfoTip } from "@/components/InfoTip";
import { Card } from "@/components/ui/Card";
import { fetchPresetSymbols, fetchSymbols, type SymbolInfo } from "@/lib/api";
import { useAppStore } from "@/lib/app-store-context";
import { usePortfolio } from "@/lib/portfolio-context";
import {
  type StrategyLabOptionsResponse,
  type StrategyLabRunResponse,
  type StrategySpecRequest,
  fetchStrategyLabOptions,
  runStrategyLab,
} from "@/lib/strategy-lab/client";
import { STRATEGY_LAB_SECTION_DESCRIPTIONS } from "@/lib/strategy-lab/glossary";
import {
  buildStrategyLabTakeaway,
  collectStrategyDiagnostics,
  formatVndCompact,
  validateStrategyLegs,
} from "@/lib/strategy-lab/helpers";
import { STRATEGY_LAB_PRESETS } from "@/lib/strategy-lab/presets";
import { todayIso } from "@/lib/timeframe";

import { StrategyLabCashFlowChart } from "./StrategyLabCashFlowChart";
import { StrategyLabComparisonTable } from "./StrategyLabComparisonTable";
import {
  type CashYieldMode,
  type DatePreset,
  type LotMode,
  StrategyLabControls,
} from "./StrategyLabControls";
import { StrategyLabDrawdownChart } from "./StrategyLabDrawdownChart";
import { StrategyLabEquityChart } from "./StrategyLabEquityChart";

const DEFAULT_TICKERS = ["FPT", "VNM", "HPG", "VCB", "MWG"];

function computeStartFromPreset(preset: Exclude<DatePreset, "custom">, endIso: string): string {
  const years = Number(preset.slice(0, -1));
  const endDate = new Date(`${endIso}T00:00:00Z`);
  if (Number.isNaN(endDate.getTime())) return endIso;
  endDate.setUTCFullYear(endDate.getUTCFullYear() - years);
  return endDate.toISOString().slice(0, 10);
}

function cloneInitialPreset(): StrategySpecRequest[] {
  const initial = STRATEGY_LAB_PRESETS[0]?.strategies ?? [];
  return initial.map((s) => ({
    ...s,
    funding: s.funding ? { id: s.funding.id, params: { ...(s.funding.params ?? {}) } } : undefined,
    allocation: s.allocation
      ? { id: s.allocation.id, params: { ...(s.allocation.params ?? {}) } }
      : undefined,
    trend_filter: s.trend_filter
      ? { ...s.trend_filter }
      : { enabled: false, scope: "benchmark", sma_window: 200, reallocate_cash: true },
    rebalance_trigger: s.rebalance_trigger
      ? { ...s.rebalance_trigger }
      : { mode: "none", frequency: "quarterly", drift_band: 0.05 },
  }));
}

export function StrategyLabPage() {
  // Read-only settings reference for outdated-banner detection; Strategy Lab state stays local.
  const { settings } = useAppStore();
  const { symbols: portfolioSymbols } = usePortfolio();

  const [options, setOptions] = useState<StrategyLabOptionsResponse | null>(null);
  const [availableSymbols, setAvailableSymbols] = useState<SymbolInfo[]>([]);

  const [symbols, setSymbols] = useState<string[]>(DEFAULT_TICKERS);
  const [vn30Loading, setVn30Loading] = useState(false);

  const defaultEnd = useMemo(() => todayIso(), []);
  const [datePreset, setDatePreset] = useState<DatePreset>("3Y");
  const [start, setStart] = useState<string>(() => computeStartFromPreset("3Y", defaultEnd));
  const [end, setEnd] = useState<string>(defaultEnd);

  const [totalBudgetVnd, setTotalBudgetVnd] = useState<string>("100000000");
  const [lotMode, setLotMode] = useState<LotMode>("board_lot_100");
  const [cashYieldMode, setCashYieldMode] = useState<CashYieldMode>("zero");
  const [benchmark, setBenchmark] = useState<string>("VNINDEX");
  const [strategies, setStrategies] = useState<StrategySpecRequest[]>(() => cloneInitialPreset());

  const [result, setResult] = useState<StrategyLabRunResponse | null>(null);
  const [lastRunSignature, setLastRunSignature] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchStrategyLabOptions()
      .then((res) => {
        if (active) setOptions(res);
      })
      .catch(() => {
        // Controls fall back to built-in options if metadata fetch fails.
      });
    fetchSymbols()
      .then((res) => {
        if (active) setAvailableSymbols(res.symbols ?? []);
      })
      .catch(() => {
        // Users can still type tickers manually.
      });
    return () => {
      active = false;
    };
  }, []);

  function handleDatePresetChange(next: DatePreset) {
    setDatePreset(next);
    if (next !== "custom") {
      setStart(computeStartFromPreset(next, end));
    }
  }

  function handleImportPortfolio() {
    if (portfolioSymbols.length === 0) return;
    const cap = options?.max_stocks ?? 30;
    setSymbols(portfolioSymbols.slice(0, cap));
  }

  async function handleLoadVn30() {
    setVn30Loading(true);
    setError(null);
    try {
      const preset = await fetchPresetSymbols("VN30");
      const cap = options?.max_stocks ?? 30;
      setSymbols(preset.symbols.slice(0, cap));
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load VN30 preset.");
    } finally {
      setVn30Loading(false);
    }
  }

  const budgetNumber = Number(totalBudgetVnd);
  const validationErrors = useMemo(() => {
    const legCheck = validateStrategyLegs(strategies, options?.max_strategies ?? 6);
    const errors = [...legCheck.errors];
    if (!Number.isFinite(budgetNumber) || budgetNumber <= 0) {
      errors.push("Total budget must be greater than 0 VND.");
    }
    if (!start || !end || start >= end) {
      errors.push("Start date must be earlier than end date.");
    }
    return errors;
  }, [strategies, options?.max_strategies, budgetNumber, start, end]);

  const currentSignature = useMemo(
    () =>
      JSON.stringify({
        symbols,
        start,
        end,
        totalBudgetVnd: budgetNumber,
        lotMode,
        cashYieldMode,
        benchmark,
        strategies,
        settings,
      }),
    [symbols, start, end, budgetNumber, lotMode, cashYieldMode, benchmark, strategies, settings],
  );

  const isOutdated =
    result !== null && lastRunSignature !== null && lastRunSignature !== currentSignature;

  async function handleRun() {
    if (symbols.length === 0 || validationErrors.length > 0) return;
    setLoading(true);
    setError(null);
    try {
      const response = await runStrategyLab({
        symbols,
        start,
        end,
        total_budget_vnd: budgetNumber,
        lot_mode: lotMode,
        cash_yield_mode: cashYieldMode,
        max_weight: options?.defaults?.max_weight ?? 0.35,
        benchmark,
        strategies,
      });
      setResult(response);
      setLastRunSignature(currentSignature);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to run Strategy Lab simulation.");
    } finally {
      setLoading(false);
    }
  }

  const takeaway = useMemo(() => {
    if (!result) return null;
    const lead = buildStrategyLabTakeaway(result.strategies, result.baselines);
    const bestXirr = [...result.strategies]
      .filter((s) => s.metrics.xirr !== null && s.metrics.xirr !== undefined)
      .sort((a, b) => (b.metrics.xirr ?? -Infinity) - (a.metrics.xirr ?? -Infinity))[0];
    const lowestDd = [...result.strategies].sort(
      (a, b) => b.metrics.max_drawdown - a.metrics.max_drawdown,
    )[0];
    const lowestCost = [...result.strategies].sort(
      (a, b) => a.metrics.cost_drag_pct - b.metrics.cost_drag_pct,
    )[0];

    return { lead, bestXirr, lowestDd, lowestCost };
  }, [result]);

  const diagnostics = useMemo(() => {
    if (!result) return null;
    return collectStrategyDiagnostics(result.strategies);
  }, [result]);

  return (
    <div className="space-y-6">
      <StrategyLabControls
        options={options}
        availableSymbols={availableSymbols}
        portfolioSymbols={portfolioSymbols}
        symbols={symbols}
        onSymbolsChange={setSymbols}
        onImportPortfolio={handleImportPortfolio}
        onLoadVn30={handleLoadVn30}
        vn30Loading={vn30Loading}
        datePreset={datePreset}
        onDatePresetChange={handleDatePresetChange}
        start={start}
        end={end}
        onStartChange={setStart}
        onEndChange={setEnd}
        totalBudgetVnd={totalBudgetVnd}
        onTotalBudgetChange={setTotalBudgetVnd}
        lotMode={lotMode}
        onLotModeChange={setLotMode}
        cashYieldMode={cashYieldMode}
        onCashYieldModeChange={setCashYieldMode}
        benchmark={benchmark}
        onBenchmarkChange={setBenchmark}
        strategies={strategies}
        onStrategiesChange={setStrategies}
        validationErrors={validationErrors}
        onRun={handleRun}
        loading={loading}
      />

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-negative/30 bg-negative-subtle px-4 py-3 text-sm text-negative"
        >
          {error}
        </div>
      )}

      {isOutdated && (
        <div className="rounded-lg border border-warn-border bg-warn-subtle px-4 py-2.5 text-xs font-medium text-warn">
          Inputs changed — re-run to update.
        </div>
      )}

      {loading && !result && (
        <Card className="py-10 text-center text-sm text-fg-secondary">
          Running Strategy Lab simulation across {strategies.length} strategies...
        </Card>
      )}

      {result && takeaway && (
        <div className="space-y-5">
          {/* Plain-English Takeaway */}
          <div className="space-y-2 rounded-lg border border-hairline bg-raised px-4 py-3.5">
            <p className="flex items-center text-sm font-medium text-fg">
              <span>{takeaway.lead}</span>
              <InfoTip text={STRATEGY_LAB_SECTION_DESCRIPTIONS.takeaway} />
            </p>
            <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-fg-secondary">
              {takeaway.bestXirr && (
                <span>
                  Highest XIRR: <strong className="text-fg">{takeaway.bestXirr.label}</strong>{" "}
                  ({((takeaway.bestXirr.metrics.xirr ?? 0) * 100).toFixed(2)}%)
                </span>
              )}
              {takeaway.lowestDd && (
                <span>
                  Smallest Max Drawdown:{" "}
                  <strong className="text-fg">{takeaway.lowestDd.label}</strong>{" "}
                  ({(takeaway.lowestDd.metrics.max_drawdown * 100).toFixed(2)}%)
                </span>
              )}
              {takeaway.lowestCost && (
                <span>
                  Lowest Cost Drag:{" "}
                  <strong className="text-fg">{takeaway.lowestCost.label}</strong>{" "}
                  ({formatVndCompact(takeaway.lowestCost.metrics.total_fees_and_tax_vnd)})
                </span>
              )}
            </div>
          </div>

          {diagnostics &&
            (diagnostics.zeroSellIdenticalNote || diagnostics.strategyNotes.length > 0) && (
              <div
                role="note"
                className="space-y-1.5 rounded-lg border border-hairline bg-surface px-4 py-3 text-xs leading-relaxed text-fg-secondary"
              >
                <p className="font-medium text-fg">Strategy Execution & Rebalance Notes</p>
                {diagnostics.zeroSellIdenticalNote && (
                  <p className="text-fg">{diagnostics.zeroSellIdenticalNote}</p>
                )}
                {diagnostics.strategyNotes.length > 0 && (
                  <ul className="list-disc space-y-1 pl-4">
                    {diagnostics.strategyNotes.map((note, idx) => (
                      <li key={`${note.id}-${idx}`}>
                        <strong className="text-fg">{note.label}:</strong> {note.message}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

          <StrategyLabEquityChart result={result} />
          <StrategyLabCashFlowChart result={result} />
          <StrategyLabDrawdownChart result={result} />
          <StrategyLabComparisonTable result={result} />

          {result.warnings.length > 0 && (
            <details className="rounded-lg border border-hairline bg-surface px-4 py-3 text-xs text-fg-secondary">
              <summary className="cursor-pointer font-medium text-fg">
                Methodology & data notes ({result.warnings.length})
              </summary>
              <ul className="mt-2 list-disc space-y-1 pl-4">
                {result.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}
    </div>
  );
}
