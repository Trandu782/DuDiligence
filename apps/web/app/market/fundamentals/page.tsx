import type { Metadata } from "next";

import { FundamentalsAnalysis } from "@/components/FundamentalsAnalysis";

export const metadata: Metadata = { title: "Fundamentals" };

export default function MarketFundamentalsPage() {
  return <FundamentalsAnalysis />;
}
