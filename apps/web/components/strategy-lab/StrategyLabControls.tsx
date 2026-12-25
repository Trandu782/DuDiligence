"use client";

import { useMemo, useState } from "react";

import { InfoTip } from "@/components/InfoTip";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { inputClass, inputCompactClass, selectClass } from "@/components/ui/Field";
import { XIcon } from "@/components/ui/Icons";
import { formatBenchmarkCodeLabel, type SymbolInfo } from "@/lib/api";
import type {
  StrategyLabOptionsResponse,
  StrategySpecRequest,
} from "@/lib/strategy-lab/client";
import {
  STRATEGY_LAB_ALLOCATION_AXIS_TIP,
  STRATEGY_LAB_ALLOCATION_PARAM_DESCRIPTIONS,
  STRATEGY_LAB_CASH_YIELD_DESCRIPTIONS,
  STRATEGY_LAB_FUNDING_AXIS_TIP,
  STRATEGY_LAB_GLOSSARY,
  STRATEGY_LAB_LOT_MODE_DESCRIPTIONS,
  STRATEGY_LAB_REBALANCE_AXIS_TIP,
  STRATEGY_LAB_REBALANCE_DESCRIPTIONS,
  STRATEGY_LAB_SECTION_DESCRIPTIONS,
  STRATEGY_LAB_SETUP_DESCRIPTIONS,
  STRATEGY_LAB_TREND_FILTER_DESCRIPTIONS,
  getAllocationDescription,
  getFundingDescription,
} from "@/lib/strategy-lab/glossary";
import { getRebalanceTriggerHints } from "@/lib/strategy-lab/helpers";
import { STRATEGY_LAB_PRESETS } from "@/lib/strategy-lab/presets";

export type DatePreset = "1Y" | "2Y" | "3Y" | "5Y" | "custom";
export type LotMode = "fractional" | "board_lot_100";
export type CashYieldMode = "zero" | "risk_free";

const MAX_TICKERS = 30;
const MAX_STRATEGIES = 6;

const FALLBACK_FUNDING_OPTIONS = [
  { id: "lump_sum", name: "Lump Sum" },
  { id: "fixed_dca", name: "Fixed DCA" },
  { id: "contribute_underweight_dca", name: "Contribute-to-Underweight DCA" },
  { id: "dip_boosted_dca", name: "Dip-Boosted DCA" },
  { id: "value_averaging", name: "Value Averaging" },
] as const;

const FALLBACK_ALLOCATION_OPTIONS = [
  { id: "equal_weight", name: "Equal Weight (1/N)" },
  { id: "min_variance", name: "Minimum Variance" },
  { id: "max_sharpe", name: "Max Sharpe (Tangency)" },
  { id: "inverse_volatility", name: "Inverse Volatility" },
  { id: "custom_weights", name: "Custom Weights" },
  { id: "momentum_top_k", name: "Momentum Top-K" },
  { id: "low_volatility_top_k", name: "Low Volatility Top-K" },
  { id: "quality_value_top_k", name: "Quality-Value Top-K" },
] as const;

const DATE_PRESETS: readonly DatePreset[] = ["1Y", "2Y", "3Y", "5Y", "custom"];

export interface StrategyLabControlsProps {
  options: StrategyLabOptionsResponse | null;
  availableSymbols: SymbolInfo[];
  portfolioSymbols: string[];
  symbols: string[];
  onSymbolsChange: (next: string[]) => void;
  onImportPortfolio: () => void;
  onLoadVn30: () => void;
  vn30Loading: boolean;
  datePreset: DatePreset;
  onDatePresetChange: (preset: DatePreset) => void;
  start: string;
  end: string;
  onStartChange: (value: string) => void;
  onEndChange: (value: string) => void;
  totalBudgetVnd: string;
  onTotalBudgetChange: (value: string) => void;
  lotMode: LotMode;
  onLotModeChange: (value: LotMode) => void;
  cashYieldMode: CashYieldMode;
  onCashYieldModeChange: (value: CashYieldMode) => void;
  benchmark: string;
  onBenchmarkChange: (value: string) => void;
  strategies: StrategySpecRequest[];
  onStrategiesChange: (next: StrategySpecRequest[]) => void;
  validationErrors: string[];
  onRun: () => void;
  loading: boolean;
}

function defaultFundingParams(fundingId: string): Record<string, unknown> {
  if (fundingId === "fixed_dca" || fundingId === "contribute_underweight_dca") {
    return { frequency: "monthly" };
  }
  if (fundingId === "dip_boosted_dca") {
    return {
      frequency: "monthly",
      base_share: 0.75,
      reserve_share: 0.25,
      drawdown_thresholds: [-0.08, -0.15],
      trigger_source: "benchmark",
      cooldown_days: 20,
    };
  }
  if (fundingId === "value_averaging") {
    return { frequency: "monthly", target_monthly_growth_pct: 0.008 };
  }
  return {};
}

function defaultAllocationParams(allocationId: string): Record<string, unknown> {
  if (allocationId === "min_variance" || allocationId === "max_sharpe") {
    return { lookback_days: 252 };
  }
  if (allocationId === "inverse_volatility") {
    return { lookback_days: 126 };
  }
  if (allocationId === "momentum_top_k") {
    return { top_k: 5, lookback_days: 126, skip_days: 21, weighting: "equal" };
  }
  if (allocationId === "low_volatility_top_k") {
    return { top_k: 5, lookback_days: 126, weighting: "equal" };
  }
  if (allocationId === "quality_value_top_k") {
    return { top_k: 5, value_metric: "pe", scoring: "rank", weighting: "equal" };
  }
  return {};
}

function makeUniqueId(base: string, existing: StrategySpecRequest[]): string {
  const taken = new Set(existing.map((s) => s.id));
  if (!taken.has(base)) return base;
  let i = 2;
  while (taken.has(`${base}_${i}`)) i += 1;
  return `${base}_${i}`;
}

export function StrategyLabControls({
  options,
  availableSymbols,
  portfolioSymbols,
  symbols,
  onSymbolsChange,
  onImportPortfolio,
  onLoadVn30,
  vn30Loading,
  datePreset,
  onDatePresetChange,
  start,
  end,
  onStartChange,
  onEndChange,
  totalBudgetVnd,
  onTotalBudgetChange,
  lotMode,
  onLotModeChange,
  cashYieldMode,
  onCashYieldModeChange,
  benchmark,
  onBenchmarkChange,
  strategies,
  onStrategiesChange,
  validationErrors,
  onRun,
  loading,
}: StrategyLabControlsProps) {
  const [tickerInput, setTickerInput] = useState("");

  const maxStocks = options?.max_stocks ?? MAX_TICKERS;
  const maxStrategies = options?.max_strategies ?? MAX_STRATEGIES;
  const fundingChoices = options?.funding_schedules?.length
    ? options.funding_schedules
    : FALLBACK_FUNDING_OPTIONS;
  const allocationChoices = options?.allocation_strategies?.length
    ? options.allocation_strategies
    : FALLBACK_ALLOCATION_OPTIONS;
  const benchmarkChoices = options?.benchmarks?.length ? options.benchmarks : ["VNINDEX"];

  const filteredSuggestions = useMemo(() => {
    const q = tickerInput.trim().toUpperCase();
    if (!q) return [];
    const selectedSet = new Set(symbols);
    return availableSymbols
      .filter((s) => !selectedSet.has(s.code) && s.code.toUpperCase().includes(q))
      .slice(0, 8);
  }, [availableSymbols, tickerInput, symbols]);

  function addTicker(raw: string) {
    const code = raw.trim().toUpperCase();
    if (!code) return;
    if (symbols.includes(code) || symbols.length >= maxStocks) return;
    onSymbolsChange([...symbols, code]);
    setTickerInput("");
  }

  function removeTicker(code: string) {
    onSymbolsChange(symbols.filter((s) => s !== code));
  }

  function updateStrategy(index: number, patch: Partial<StrategySpecRequest>) {
    onStrategiesChange(
      strategies.map((s, idx) => (idx === index ? { ...s, ...patch } : s)),
    );
  }

  function addStrategy() {
    if (strategies.length >= maxStrategies) return;
    const id = makeUniqueId("strategy", strategies);
    onStrategiesChange([
      ...strategies,
      {
        id,
        label: `Strategy ${strategies.length + 1}`,
        funding: { id: "fixed_dca", params: { frequency: "monthly" } },
        allocation: { id: "equal_weight", params: {} },
        trend_filter: {
          enabled: false,
          scope: "benchmark",
          sma_window: 200,
          reallocate_cash: true,
        },
        rebalance_trigger: {
          mode: "none",
          frequency: "quarterly",
          drift_band: 0.05,
        },
      },
    ]);
  }

  function removeStrategy(index: number) {
    if (strategies.length <= 1) return;
    onStrategiesChange(strategies.filter((_, idx) => idx !== index));
  }

  function applyPreset(presetId: string) {
    const preset = STRATEGY_LAB_PRESETS.find((p) => p.id === presetId);
    if (!preset) return;
    onStrategiesChange(
      preset.strategies.map((s) => ({
        ...s,
        funding: s.funding
          ? { id: s.funding.id, params: { ...(s.funding.params ?? {}) } }
          : { id: "lump_sum", params: {} },
        allocation: s.allocation
          ? { id: s.allocation.id, params: { ...(s.allocation.params ?? {}) } }
          : { id: "equal_weight", params: {} },
        trend_filter: s.trend_filter
          ? { ...s.trend_filter }
          : {
              enabled: false,
              scope: "benchmark",
              sma_window: 200,
              reallocate_cash: true,
            },
        rebalance_trigger: s.rebalance_trigger
          ? { ...s.rebalance_trigger }
          : { mode: "none", frequency: "quarterly", drift_band: 0.05 },
      })),
    );
  }

  return (
    <div className="space-y-4">
      {/* Global Simulation Controls */}
      <Card className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-medium text-fg">Simulation Setup</h2>
          <Badge tone="neutral">
            {symbols.length} / {maxStocks} tickers
          </Badge>
        </div>

        {/* Ticker Selector */}
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label
              htmlFor="sl-ticker-input"
              className="flex items-center text-xs font-medium text-fg-secondary"
            >
              Tickers (up to {maxStocks})
              <InfoTip text={STRATEGY_LAB_SETUP_DESCRIPTIONS.tickers} />
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={onImportPortfolio}
                disabled={portfolioSymbols.length === 0 || loading}
              >
                Import Portfolio ({portfolioSymbols.length})
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={onLoadVn30}
                disabled={vn30Loading || loading}
              >
                {vn30Loading ? "Loading VN30..." : "Load VN30 Preset"}
              </Button>
              {symbols.length > 0 && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onSymbolsChange([])}
                  disabled={loading}
                >
                  Clear
                </Button>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-[200px] flex-1">
              <input
                id="sl-ticker-input"
                type="text"
                value={tickerInput}
                onChange={(e) => setTickerInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addTicker(tickerInput);
                  }
                }}
                placeholder="Add ticker (e.g. FPT, VNM, HPG)..."
                className={`${inputClass} w-full`}
                disabled={loading || symbols.length >= maxStocks}
              />
              {filteredSuggestions.length > 0 && (
                <ul className="absolute z-20 mt-1 max-h-52 w-full overflow-auto rounded-lg border border-strong bg-surface py-1 shadow-lg">
                  {filteredSuggestions.map((s) => (
                    <li key={s.code}>
                      <button
                        type="button"
                        onClick={() => addTicker(s.code)}
                        className="flex w-full items-center justify-between px-3 py-1.5 text-left text-xs hover:bg-raised"
                      >
                        <span className="font-mono font-medium text-fg">{s.code}</span>
                        <span className="truncate pl-2 text-fg-muted">
                          {s.name ?? s.exchange ?? ""}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <Button
              variant="secondary"
              onClick={() => addTicker(tickerInput)}
              disabled={!tickerInput.trim() || loading || symbols.length >= maxStocks}
            >
              Add
            </Button>
          </div>

          {symbols.length > 0 && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {symbols.map((code) => (
                <span
                  key={code}
                  className="inline-flex items-center gap-1 rounded-md border border-hairline bg-raised px-2 py-1 font-mono text-xs text-fg"
                >
                  {code}
                  <button
                    type="button"
                    aria-label={`Remove ${code}`}
                    onClick={() => removeTicker(code)}
                    className="text-fg-muted hover:text-fg"
                    disabled={loading}
                  >
                    <XIcon size={12} />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Date Range, Budget, Lot Mode, Cash Yield, Benchmark */}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          <div className="space-y-1.5 sm:col-span-2 lg:col-span-2">
            <span className="flex items-center text-xs font-medium text-fg-secondary">
              Date Range
              <InfoTip text={STRATEGY_LAB_SETUP_DESCRIPTIONS.date_range} />
            </span>
            <div className="flex flex-wrap gap-1">
              {DATE_PRESETS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => onDatePresetChange(preset)}
                  className={`rounded-md border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                    datePreset === preset
                      ? "border-accent bg-accent-subtle text-accent-ink"
                      : "border-hairline bg-raised text-fg-secondary hover:text-fg"
                  }`}
                >
                  {preset === "custom" ? "Custom" : preset}
                </button>
              ))}
            </div>
            {datePreset === "custom" && (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <input
                  type="date"
                  aria-label="Start date"
                  value={start}
                  onChange={(e) => onStartChange(e.target.value)}
                  className={inputCompactClass}
                />
                <span className="text-xs text-fg-muted">to</span>
                <input
                  type="date"
                  aria-label="End date"
                  value={end}
                  onChange={(e) => onEndChange(e.target.value)}
                  className={inputCompactClass}
                />
              </div>
            )}
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="sl-budget"
              className="flex items-center text-xs font-medium text-fg-secondary"
            >
              Total Budget (VND)
              <InfoTip text={STRATEGY_LAB_SETUP_DESCRIPTIONS.total_budget} />
            </label>
            <input
              id="sl-budget"
              type="number"
              min={1_000_000}
              step={10_000_000}
              value={totalBudgetVnd}
              onChange={(e) => onTotalBudgetChange(e.target.value)}
              className={`${inputClass} w-full font-mono tabular-nums`}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="sl-lot-mode" className="flex items-center text-xs font-medium text-fg-secondary">
              Lot Mode
              <InfoTip text={STRATEGY_LAB_SETUP_DESCRIPTIONS.lot_mode} />
            </label>
            <select
              id="sl-lot-mode"
              value={lotMode}
              onChange={(e) => onLotModeChange(e.target.value as LotMode)}
              className={`${selectClass} w-full`}
            >
              <option value="board_lot_100">VN 100-Share Board Lot</option>
              <option value="fractional">Fractional</option>
            </select>
            <p className="text-[11px] leading-snug text-fg-muted">
              {STRATEGY_LAB_LOT_MODE_DESCRIPTIONS[lotMode]}
            </p>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="sl-cash-yield"
              className="flex items-center text-xs font-medium text-fg-secondary"
            >
              Cash Yield
              <InfoTip text={STRATEGY_LAB_SETUP_DESCRIPTIONS.cash_yield} />
            </label>
            <select
              id="sl-cash-yield"
              value={cashYieldMode}
              onChange={(e) => onCashYieldModeChange(e.target.value as CashYieldMode)}
              className={`${selectClass} w-full`}
            >
              <option value="zero">0% (Idle Cash)</option>
              <option value="risk_free">Risk-Free Rate</option>
            </select>
            <p className="text-[11px] leading-snug text-fg-muted">
              {STRATEGY_LAB_CASH_YIELD_DESCRIPTIONS[cashYieldMode]}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-4">
          <div className="flex items-center gap-2">
            <label
              htmlFor="sl-benchmark"
              className="flex items-center text-xs font-medium text-fg-secondary"
            >
              Benchmark
              <InfoTip text={STRATEGY_LAB_SETUP_DESCRIPTIONS.benchmark} />
            </label>
            <select
              id="sl-benchmark"
              value={benchmark}
              onChange={(e) => onBenchmarkChange(e.target.value)}
              className={selectClass}
            >
              {benchmarkChoices.map((code) => (
                <option key={code} value={code}>
                  {formatBenchmarkCodeLabel(code)}
                </option>
              ))}
            </select>
          </div>
          <span className="text-xs text-fg-muted">
            Window: <span className="font-mono text-fg-secondary">{start}</span> to{" "}
            <span className="font-mono text-fg-secondary">{end}</span>
          </span>
        </div>
      </Card>

      {/* Quick Presets */}
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium text-fg">Quick Presets</h2>
          <span className="text-xs text-fg-muted">
            {STRATEGY_LAB_SECTION_DESCRIPTIONS.quick_presets}
          </span>
        </div>
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          {STRATEGY_LAB_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              onClick={() => applyPreset(preset.id)}
              disabled={loading}
              className="flex flex-col items-start rounded-lg border border-hairline bg-raised p-3 text-left transition-colors hover:border-strong hover:bg-surface disabled:opacity-50"
            >
              <span className="text-xs font-medium text-fg">{preset.title}</span>
              <span className="mt-1 text-[11px] leading-snug text-fg-muted">
                {preset.subtitle}
              </span>
            </button>
          ))}
        </div>
      </Card>

      {/* Composable Strategy Builder */}
      <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-medium text-fg">
              Strategies ({strategies.length} / {maxStrategies})
            </h2>
            <p className="text-xs text-fg-muted">
              Compose Funding Schedule × Allocation Strategy, optional Trend Filter, and Rebalance
              Trigger.
            </p>
          </div>
          <Button
            variant="secondary"
            size="sm"
            onClick={addStrategy}
            disabled={strategies.length >= maxStrategies || loading}
          >
            + Add Strategy
          </Button>
        </div>

        <div className="space-y-3">
          {strategies.map((leg, idx) => {
            const fundingId = leg.funding?.id ?? "lump_sum";
            const fundingParams = leg.funding?.params ?? {};
            const allocationId = leg.allocation?.id ?? "equal_weight";
            const allocationParams = leg.allocation?.params ?? {};
            const trend = leg.trend_filter ?? {
              enabled: false,
              scope: "benchmark",
              sma_window: 200,
              reallocate_cash: true,
            };
            const rebal = leg.rebalance_trigger ?? {
              mode: "none",
              frequency: "quarterly",
              drift_band: 0.05,
            };

            const needsFrequency =
              fundingId === "fixed_dca" ||
              fundingId === "contribute_underweight_dca" ||
              fundingId === "dip_boosted_dca" ||
              fundingId === "value_averaging";
            const needsLookback =
              allocationId === "min_variance" ||
              allocationId === "max_sharpe" ||
              allocationId === "inverse_volatility" ||
              allocationId === "momentum_top_k" ||
              allocationId === "low_volatility_top_k";
            const needsTopK =
              allocationId === "momentum_top_k" ||
              allocationId === "low_volatility_top_k" ||
              allocationId === "quality_value_top_k";
            const isQualityValue = allocationId === "quality_value_top_k";
            const selectedFundingOpt = fundingChoices.find((opt) => opt.id === fundingId) as
              | { id: string; name: string; description?: string | null }
              | undefined;
            const selectedAllocationOpt = allocationChoices.find(
              (opt) => opt.id === allocationId,
            ) as { id: string; name: string; description?: string | null } | undefined;
            const fundingDescription = getFundingDescription(
              fundingId,
              selectedFundingOpt?.description,
            );
            const allocationDescription = getAllocationDescription(
              allocationId,
              selectedAllocationOpt?.description,
            );
            const trendDescription = trend.enabled
              ? STRATEGY_LAB_TREND_FILTER_DESCRIPTIONS[trend.scope ?? "benchmark"]
              : STRATEGY_LAB_TREND_FILTER_DESCRIPTIONS.disabled;
            const rebalanceDescription =
              STRATEGY_LAB_REBALANCE_DESCRIPTIONS[rebal.mode ?? "none"];
            const rebalanceHints = getRebalanceTriggerHints({
              fundingId,
              rebalMode: rebal.mode ?? "none",
              rebalFrequency: rebal.frequency,
              start,
              end,
            });

            return (
              <div
                key={leg.id}
                className="space-y-3 rounded-lg border border-hairline bg-raised p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex min-w-[200px] flex-1 items-center gap-2">
                    <Badge tone="neutral">#{idx + 1}</Badge>
                    <input
                      type="text"
                      aria-label={`Strategy ${idx + 1} label`}
                      value={leg.label}
                      onChange={(e) => updateStrategy(idx, { label: e.target.value })}
                      className={`${inputCompactClass} w-full max-w-sm font-medium`}
                    />
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => removeStrategy(idx)}
                    disabled={strategies.length <= 1 || loading}
                  >
                    Remove
                  </Button>
                </div>

                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {/* Axis 1: Funding */}
                  <div className="space-y-1">
                    <label className="flex items-center text-[11px] font-medium text-fg-secondary">
                      Axis 1: Funding Schedule
                      <InfoTip text={STRATEGY_LAB_FUNDING_AXIS_TIP} />
                    </label>
                    <select
                      value={fundingId}
                      onChange={(e) => {
                        const nextId = e.target.value;
                        updateStrategy(idx, {
                          funding: { id: nextId, params: defaultFundingParams(nextId) },
                        });
                      }}
                      className={`${selectClass} w-full`}
                    >
                      {fundingChoices.map((opt) => (
                        <option key={opt.id} value={opt.id}>
                          {opt.name}
                        </option>
                      ))}
                    </select>
                    {needsFrequency && (
                      <select
                        aria-label="Funding frequency"
                        value={String(fundingParams.frequency ?? "monthly")}
                        onChange={(e) =>
                          updateStrategy(idx, {
                            funding: {
                              id: fundingId,
                              params: { ...fundingParams, frequency: e.target.value },
                            },
                          })
                        }
                        className={`${inputCompactClass} mt-1 w-full`}
                      >
                        <option value="weekly">Weekly</option>
                        <option value="biweekly">Biweekly</option>
                        <option value="monthly">Monthly</option>
                      </select>
                    )}
                    {fundingDescription && (
                      <p className="pt-1 text-[11px] leading-snug text-fg-muted">
                        {fundingDescription}
                      </p>
                    )}
                  </div>

                  {/* Axis 2: Allocation */}
                  <div className="space-y-1">
                    <label className="flex items-center text-[11px] font-medium text-fg-secondary">
                      Axis 2: Allocation Strategy
                      <InfoTip
                        text={
                          isQualityValue
                            ? `${STRATEGY_LAB_ALLOCATION_AXIS_TIP} ${STRATEGY_LAB_GLOSSARY.quality_value_factor.tip}`
                            : STRATEGY_LAB_ALLOCATION_AXIS_TIP
                        }
                      />
                    </label>
                    <select
                      value={allocationId}
                      onChange={(e) => {
                        const nextId = e.target.value;
                        updateStrategy(idx, {
                          allocation: { id: nextId, params: defaultAllocationParams(nextId) },
                        });
                      }}
                      className={`${selectClass} w-full`}
                    >
                      {allocationChoices.map((opt) => (
                        <option key={opt.id} value={opt.id}>
                          {opt.name}
                        </option>
                      ))}
                    </select>
                    {(needsLookback || needsTopK) && (
                      <div className="mt-1 flex gap-2">
                        {needsLookback && (
                          <div className="flex flex-1 flex-col gap-0.5">
                            <span className="flex items-center text-[10px] text-fg-muted">
                              Lookback (days)
                              <InfoTip
                                text={STRATEGY_LAB_ALLOCATION_PARAM_DESCRIPTIONS.lookback_days}
                              />
                            </span>
                            <input
                              type="number"
                              aria-label="Lookback days"
                              min={60}
                              max={504}
                              value={Number(allocationParams.lookback_days ?? 126)}
                              onChange={(e) =>
                                updateStrategy(idx, {
                                  allocation: {
                                    id: allocationId,
                                    params: {
                                      ...allocationParams,
                                      lookback_days: Number(e.target.value) || 126,
                                    },
                                  },
                                })
                              }
                              placeholder="Lookback"
                              title={STRATEGY_LAB_ALLOCATION_PARAM_DESCRIPTIONS.lookback_days}
                              className={`${inputCompactClass} w-full font-mono tabular-nums`}
                            />
                          </div>
                        )}
                        {needsTopK && (
                          <div className="flex w-24 flex-col gap-0.5">
                            <span className="flex items-center text-[10px] text-fg-muted">
                              Top K
                              <InfoTip text={STRATEGY_LAB_ALLOCATION_PARAM_DESCRIPTIONS.top_k} />
                            </span>
                            <input
                              type="number"
                              aria-label="Top K"
                              min={1}
                              max={30}
                              value={Number(allocationParams.top_k ?? 5)}
                              onChange={(e) =>
                                updateStrategy(idx, {
                                  allocation: {
                                    id: allocationId,
                                    params: {
                                      ...allocationParams,
                                      top_k: Number(e.target.value) || 5,
                                    },
                                  },
                                })
                              }
                              placeholder="Top K"
                              title={STRATEGY_LAB_ALLOCATION_PARAM_DESCRIPTIONS.top_k}
                              className={`${inputCompactClass} w-full font-mono tabular-nums`}
                            />
                          </div>
                        )}
                      </div>
                    )}
                    {allocationDescription && (
                      <p className="pt-1 text-[11px] leading-snug text-fg-muted">
                        {allocationDescription}
                      </p>
                    )}
                  </div>

                  {/* Overlay: Trend Filter */}
                  <div className="space-y-1">
                    <label className="flex items-center text-[11px] font-medium text-fg-secondary">
                      Trend Filter Overlay
                      <InfoTip text={STRATEGY_LAB_GLOSSARY.trend_filter.tip} />
                    </label>
                    <label className="flex h-11 md:h-9 items-center gap-2 rounded-lg border border-strong bg-surface px-3 text-xs text-fg">
                      <input
                        type="checkbox"
                        checked={Boolean(trend.enabled)}
                        onChange={(e) =>
                          updateStrategy(idx, {
                            trend_filter: { ...trend, enabled: e.target.checked },
                          })
                        }
                        className="accent-accent"
                      />
                      Rotate to cash below SMA
                    </label>
                    {trend.enabled && (
                      <div className="mt-1 flex gap-2">
                        <select
                          aria-label="Trend filter scope"
                          value={trend.scope ?? "benchmark"}
                          onChange={(e) =>
                            updateStrategy(idx, {
                              trend_filter: {
                                ...trend,
                                scope: e.target.value as "benchmark" | "per_stock",
                              },
                            })
                          }
                          className={`${inputCompactClass} flex-1`}
                        >
                          <option value="benchmark">Benchmark</option>
                          <option value="per_stock">Per Stock</option>
                        </select>
                        <input
                          type="number"
                          aria-label="SMA window"
                          min={20}
                          max={300}
                          value={trend.sma_window ?? 200}
                          onChange={(e) =>
                            updateStrategy(idx, {
                              trend_filter: {
                                ...trend,
                                sma_window: Math.max(20, Math.min(300, Number(e.target.value) || 200)),
                              },
                            })
                          }
                          title="Moving average window (trading days)"
                          className={`${inputCompactClass} w-20 font-mono tabular-nums`}
                        />
                      </div>
                    )}
                    <p className="pt-1 text-[11px] leading-snug text-fg-muted">
                      {trendDescription}
                    </p>
                  </div>

                  {/* Rebalance Trigger */}
                  <div className="space-y-1">
                    <label className="flex items-center text-[11px] font-medium text-fg-secondary">
                      Rebalance Trigger
                      <InfoTip text={STRATEGY_LAB_REBALANCE_AXIS_TIP} />
                    </label>
                    <select
                      value={rebal.mode ?? "none"}
                      onChange={(e) =>
                        updateStrategy(idx, {
                          rebalance_trigger: {
                            ...rebal,
                            mode: e.target.value as "none" | "calendar" | "threshold_band",
                          },
                        })
                      }
                      className={`${selectClass} w-full`}
                    >
                      <option value="none">None (no active selling)</option>
                      <option value="calendar">Calendar Schedule</option>
                      <option value="threshold_band">Drift Threshold Band</option>
                    </select>
                    {rebal.mode === "calendar" && (
                      <select
                        aria-label="Rebalance frequency"
                        value={rebal.frequency ?? "quarterly"}
                        onChange={(e) =>
                          updateStrategy(idx, {
                            rebalance_trigger: {
                              ...rebal,
                              frequency: e.target.value as
                                | "weekly"
                                | "biweekly"
                                | "monthly"
                                | "quarterly"
                                | "annual",
                            },
                          })
                        }
                        className={`${inputCompactClass} mt-1 w-full`}
                      >
                        <option value="monthly">Monthly</option>
                        <option value="quarterly">Quarterly</option>
                        <option value="annual">Annual</option>
                      </select>
                    )}
                    {rebal.mode === "threshold_band" && (
                      <input
                        type="number"
                        aria-label="Drift band"
                        min={0.01}
                        max={0.5}
                        step={0.01}
                        value={rebal.drift_band ?? 0.05}
                        onChange={(e) =>
                          updateStrategy(idx, {
                            rebalance_trigger: {
                              ...rebal,
                              drift_band: Math.max(0.01, Math.min(0.5, Number(e.target.value) || 0.05)),
                            },
                          })
                        }
                        title="Drift band fraction (e.g. 0.05 = 5%)"
                        className={`${inputCompactClass} mt-1 w-full font-mono tabular-nums`}
                      />
                    )}
                    <p className="pt-1 text-[11px] leading-snug text-fg-muted">
                      {rebalanceDescription}
                    </p>
                    {rebalanceHints.map((hint) => (
                      <p key={hint} className="text-[11px] leading-snug text-warn">
                        {hint}
                      </p>
                    ))}
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        {validationErrors.length > 0 && (
          <ul className="list-disc space-y-1 rounded-lg border border-negative/30 bg-negative-subtle px-5 py-2.5 text-xs text-negative">
            {validationErrors.map((err) => (
              <li key={err}>{err}</li>
            ))}
          </ul>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-4">
          <p className="text-xs text-fg-muted">
            All strategies start with identical total VND budget for fair comparison.
          </p>
          <Button
            variant="primary"
            onClick={onRun}
            disabled={loading || symbols.length === 0 || validationErrors.length > 0}
          >
            {loading ? "Running simulation..." : "Run Comparison"}
          </Button>
        </div>
      </Card>
    </div>
  );
}
