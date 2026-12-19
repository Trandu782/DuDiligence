import type { Metadata } from "next";

import { Disclaimer } from "@/components/Disclaimer";
import { PnLCalculator } from "@/components/PnLCalculator";

export const metadata: Metadata = { title: "P&L" };

export default function PortfolioPnLPage() {
  return (
    <section className="space-y-6">
      <Disclaimer context="This profit and loss report" verb="is" />
      <PnLCalculator />
    </section>
  );
}
