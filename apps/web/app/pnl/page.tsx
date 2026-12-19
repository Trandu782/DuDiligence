import { redirect } from "next/navigation";

export default function LegacyPnLRedirect() {
  redirect("/portfolio/pnl");
}
