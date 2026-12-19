import type { Metadata } from "next";

import { SectorAnalysis } from "@/components/SectorAnalysis";

export const metadata: Metadata = { title: "Sectors" };

export default function MarketSectorsPage() {
  return <SectorAnalysis />;
}
