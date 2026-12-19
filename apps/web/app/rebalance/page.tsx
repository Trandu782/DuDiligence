import { redirect } from "next/navigation";

export default function LegacyRebalanceRedirect() {
  redirect("/portfolio/rebalance");
}
