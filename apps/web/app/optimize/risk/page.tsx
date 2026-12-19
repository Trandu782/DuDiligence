import type { Metadata } from "next";

import { Disclaimer } from "@/components/Disclaimer";
import { RiskCalculator } from "@/components/RiskCalculator";
import { SelectedUniverseBadge } from "@/components/SelectedUniverseBadge";

export const metadata: Metadata = { title: "Risk" };

export default function OptimizeRiskPage() {
  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 flex-1">
          <Disclaimer context="Risk metrics" />
        </div>
        <SelectedUniverseBadge />
      </div>
      <RiskCalculator />
    </section>
  );
}
