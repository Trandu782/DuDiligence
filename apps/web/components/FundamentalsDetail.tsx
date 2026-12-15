"use client";

import { useEffect, useRef, useState } from "react";

import { Card } from "@/components/ui/Card";
import { selectClass } from "@/components/ui/Field";
import {
  fetchFundamentals,
  type FundamentalsComparison,
  type PeerVariant,
} from "@/lib/api";
import { useAppStore } from "@/lib/app-store-context";
import {
  availablePeriodTypes,
  formatPeriodOptionLabel,
  fundamentalsViewState,
  periodHelperNote,
  periodsForType,
  type PeriodType,
} from "@/lib/fundamentals";

import { FundamentalsPanel } from "./FundamentalsPanel";
import { InfoTip } from "./InfoTip";

const PERIOD_TYPE_OPTIONS: Array<{ id: PeriodType; label: string }> = [
  { id: "ttm", label: "TTM" },
  { id: "annual", label: "Annual" },
  { id: "quarter", label: "Quarterly" },
];

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

interface PeriodSelection {
  symbol: string | null;
  periodType?: PeriodType;
  period?: string;
}

export function FundamentalsDetail({
  symbol,
  peerVariant = "all",
  preset,
  layout = "page",
  onLoadedMeta,
}: {
  symbol: string | null;
  peerVariant?: PeerVariant;
  preset?: string;
  layout?: "page" | "drawer";
  onLoadedMeta?: (meta: { symbol: string; companyName: string | null }) => void;
}) {
  const isDrawer = layout === "drawer";
  const { dbBackend } = useAppStore();
  const [selection, setSelection] = useState<PeriodSelection>({ symbol });
  const [comparison, setComparison] = useState<FundamentalsComparison | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const onLoadedMetaRef = useRef(onLoadedMeta);
  onLoadedMetaRef.current = onLoadedMeta;

  const activeSelection: PeriodSelection =
    selection.symbol === symbol ? selection : { symbol, periodType: undefined, period: undefined };
  const requestedType = activeSelection.periodType;
  const requestedPeriod = activeSelection.period;

  useEffect(() => {
    if (!symbol) {
      setComparison(null);
      setError(null);
      setLoading(false);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);
    fetchFundamentals(symbol, {
      period_type: requestedType,
      period: requestedPeriod,
      peer_variant: peerVariant,
      preset,
    })
      .then((payload) => {
        if (active) {
          setComparison(payload);
          onLoadedMetaRef.current?.({
            symbol: payload.symbol,
            companyName: payload.company_name?.trim() || null,
          });
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setComparison(null);
          setError(err);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [symbol, requestedType, requestedPeriod, peerVariant, preset, dbBackend]);

  if (!symbol) {
    return (
      <p className="rounded-xl border border-dashed border-strong p-6 text-sm text-fg-muted">
        Search for a ticker above to see its fundamentals against the sector.
      </p>
    );
  }

  const sameSymbolComparison =
    comparison && comparison.symbol.toUpperCase() === symbol.trim().toUpperCase()
      ? comparison
      : null;
  const currentType: PeriodType =
    requestedType ??
    ((sameSymbolComparison?.period_type as PeriodType | undefined) ?? "ttm");
  const available = sameSymbolComparison?.available_periods ?? [];
  const typeFlags = availablePeriodTypes(available);
  const periodChoices = periodsForType(available, currentType);
  const currentPeriod = requestedPeriod ?? sameSymbolComparison?.period ?? periodChoices[0] ?? "";

  const periodBar = sameSymbolComparison ? (
    <Card className={isDrawer ? "space-y-2 p-3.5" : "space-y-2 p-4"}>
      <div className="flex flex-wrap items-center justify-between gap-2.5 sm:gap-3">
        <div className={isDrawer ? "flex flex-wrap items-center gap-2.5" : "space-y-1"}>
          <span className="flex items-center whitespace-nowrap text-xs font-medium text-fg">
            Reporting period
            <InfoTip text="Switch between TTM (SSI + TCBS enrichment), audited Annual (SSI + TCBS), and Quarterly (TCBS Q1–Q4)" />
          </span>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Reporting period type">
            {PERIOD_TYPE_OPTIONS.map((option) => {
              const active = option.id === currentType;
              const enabled = typeFlags[option.id] || active;
              return (
                <button
                  key={option.id}
                  type="button"
                  disabled={!enabled}
                  aria-pressed={active}
                  title={enabled ? undefined : `No ${option.label.toLowerCase()} ratios stored for ${symbol}`}
                  onClick={() => setSelection({ symbol, periodType: option.id, period: undefined })}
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
                  {option.label}
                </button>
              );
            })}
          </div>
        </div>

        {periodChoices.length > 0 && (
          <label className="flex items-center gap-2 text-xs">
            <span className="whitespace-nowrap font-medium text-fg-secondary">Period</span>
            <select
              aria-label="Historical period"
              value={currentPeriod}
              onChange={(event) =>
                setSelection({
                  symbol,
                  periodType: currentType,
                  period: event.target.value,
                })
              }
              className={`${selectClass} max-w-full ${isDrawer ? "md:h-8" : ""}`}
            >
              {periodChoices.map((p) => (
                <option key={p} value={p}>
                  {formatPeriodOptionLabel(p, currentType)}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <p className="text-xs text-fg-muted">{periodHelperNote(currentType)}</p>
    </Card>
  ) : null;

  const state = fundamentalsViewState({ loading, error, comparison });

  if (state === "loading") {
    return (
      <div className="space-y-4">
        {periodBar}
        <Card className="text-sm text-fg-muted">
          Loading <span className="font-mono font-medium text-fg">{symbol}</span> fundamentals&hellip;
        </Card>
      </div>
    );
  }
  if (state === "no_fundamentals") {
    return (
      <div className="space-y-4">
        {periodBar}
        <Card className="text-sm text-fg-secondary">
          No fundamentals loaded for this ticker yet (
          <span className="font-mono font-medium text-fg">{symbol.toUpperCase()}</span>). It has no
          stored financial ratios in the current dataset.
        </Card>
      </div>
    );
  }
  if (state === "unavailable") {
    return (
      <div className="space-y-4">
        {periodBar}
        <p className="rounded-lg border border-warn-border bg-warn-subtle p-4 text-sm text-warn">
          Fundamentals data is not available yet: run the precompute job to populate the ratio
          tables.
        </p>
      </div>
    );
  }
  if (state === "error") {
    return (
      <div className="space-y-4">
        {periodBar}
        <p className="rounded-lg border border-negative/25 bg-negative-subtle p-4 text-sm text-negative">
          {message(error)}
        </p>
      </div>
    );
  }
  if (state === "empty" || comparison === null) {
    return (
      <div className="space-y-4">
        {periodBar}
        <Card className="text-sm text-fg-muted">
          No ratios are available for{" "}
          <span className="font-mono font-medium text-fg">{symbol.toUpperCase()}</span> under this
          peer set.
        </Card>
      </div>
    );
  }
  return (
    <div className="space-y-4">
      {periodBar}
      <FundamentalsPanel comparison={comparison} layout={layout} />
    </div>
  );
}
