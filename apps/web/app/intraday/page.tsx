import type { Metadata } from "next";

import { IntradayWorkspace } from "@/components/intraday/IntradayWorkspace";

export const metadata: Metadata = {
  title: "Real-Time Intraday Board",
  description:
    "Real-time Vietnam market board, market breadth, foreign flow, and 1-minute intraday charts.",
};

export default function IntradayPage() {
  return <IntradayWorkspace />;
}
