import { redirect } from "next/navigation";

import { isIntradayBetaEnabled } from "@/lib/intraday";

export default function MarketIndexPage() {
  redirect(isIntradayBetaEnabled() ? "/market/live" : "/market/sectors");
}
