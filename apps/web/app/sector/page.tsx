import { redirect } from "next/navigation";

export default function LegacySectorRedirect() {
  redirect("/market/sectors");
}
