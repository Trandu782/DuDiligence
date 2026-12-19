import { redirect } from "next/navigation";

export default function LegacyRiskRedirect() {
  redirect("/optimize/risk");
}
