import type { Metadata } from "next";

import { Disclaimer } from "@/components/Disclaimer";
import { RebalanceCalculator } from "@/components/RebalanceCalculator";

export const metadata: Metadata = { title: "Rebalance" };

export default function PortfolioRebalancePage() {
  return (
    <section className="space-y-6">
      <Disclaimer context="This order list" verb="is" />
      <RebalanceCalculator />
    </section>
  );
}
