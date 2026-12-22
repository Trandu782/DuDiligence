"use client";

import { useState } from "react";

import { StockPriceChart } from "@/components/charts/StockPriceChart";
import { Card } from "@/components/ui/Card";
import type { PeerVariant } from "@/lib/api";
import { useAppStore } from "@/lib/app-store-context";
import { isIntradayBetaEnabled } from "@/lib/intraday";

import { Disclaimer } from "./Disclaimer";
import { FinancialStatementsDetail } from "./FinancialStatementsDetail";
import { FundamentalsControls } from "./FundamentalsControls";
import { FundamentalsDetail } from "./FundamentalsDetail";

type FundamentalsCategory = "ratios" | "statements" | "chart";

const SUBCATEGORIES: ReadonlyArray<{ id: FundamentalsCategory; label: string }> = [
  { id: "ratios", label: "Financial ratios" },
  { id: "statements", label: "Financial statements" },
  { id: "chart", label: "Price chart" },
];

export function FundamentalsAnalysis() {
  const { v2Filter } = useAppStore();
  const [symbol, setSymbol] = useState<string | null>(null);
  const [peerVariant, setPeerVariant] = useState<PeerVariant>("all");
  const [category, setCategory] = useState<FundamentalsCategory>("ratios");

  return (
    <section className="space-y-6">
      <p className="max-w-3xl text-sm leading-6 text-fg-secondary">
        Inspect a ticker&apos;s financial ratios against its ICB level-2 sector peers or
        review its annual and quarterly Income Statement, Balance Sheet, and Cash Flow.
        Financials are only compared with their own group.
      </p>

      <div className="space-y-3">
        <FundamentalsControls
          symbol={symbol}
          peerVariant={peerVariant}
          showPeerSet={category === "ratios"}
          onSymbol={setSymbol}
          onPeerVariant={setPeerVariant}
        />

        <div
          role="group"
          aria-label="Fundamentals view"
          className="inline-flex flex-wrap items-center gap-0.5 rounded-full border border-hairline bg-raised/70 p-0.5"
        >
          {SUBCATEGORIES.map((tab) => {
            const active = tab.id === category;
            return (
              <button
                key={tab.id}
                type="button"
                aria-pressed={active}
                onClick={() => setCategory(tab.id)}
                className={`min-h-[32px] md:min-h-[28px] rounded-full px-3 text-xs font-medium transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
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
      </div>

      {category === "ratios" ? (
        <FundamentalsDetail
          symbol={symbol}
          peerVariant={peerVariant}
          preset={v2Filter.preset}
        />
      ) : category === "statements" ? (
        <FinancialStatementsDetail symbol={symbol} />
      ) : !symbol ? (
        <p className="rounded-xl border border-dashed border-strong p-6 text-sm text-fg-muted">
          Search for a ticker above to view its price chart.
        </p>
      ) : (
        <Card>
          <StockPriceChart
            symbol={symbol}
            defaultTimeframe="3m"
            allowIntraday={isIntradayBetaEnabled()}
            height={440}
          />
        </Card>
      )}

      <Disclaimer context="Fundamentals analysis" verb="is" />
    </section>
  );
}
