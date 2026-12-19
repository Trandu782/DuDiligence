import type { Metadata } from "next";

import { Disclaimer } from "@/components/Disclaimer";
import { OptimizeBuilder } from "@/components/OptimizeBuilder";

export const metadata: Metadata = { title: "Optimize" };

export default function OptimizePage() {
  return (
    <section className="space-y-6">
      <Disclaimer context="Optimizer weights" />
      <OptimizeBuilder />
    </section>
  );
}
