import type { Metadata } from "next";

import { IntradayWorkspace } from "@/components/intraday/IntradayWorkspace";

export const metadata: Metadata = {
  title: "Intraday (BETA)",
  description:
    "Experimental live Vietnam market board, market breadth, and 1-minute intraday charts.",
};

export default function IntradayPage() {
  return <IntradayWorkspace />;
}
