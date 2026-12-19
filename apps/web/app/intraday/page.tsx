import { redirect } from "next/navigation";

export default function LegacyIntradayRedirect() {
  redirect("/market/live");
}
