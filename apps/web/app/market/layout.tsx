import type { Metadata } from "next";
import type { ReactNode } from "react";

import { SubNavTabs, type SubNavTabItem } from "@/components/ui/SubNavTabs";
import { isIntradayBetaEnabled } from "@/lib/intraday";

export const metadata: Metadata = { title: "Market" };

export default function MarketLayout({ children }: { children: ReactNode }) {
  const tabs: SubNavTabItem[] = [
    ...(isIntradayBetaEnabled()
      ? [
          {
            label: "Live Board",
            href: "/market/live",
            badge: { label: "Live", tone: "live" as const },
          },
        ]
      : []),
    {
      label: "Sectors",
      href: "/market/sectors",
      badge: { label: "EOD", tone: "eod" },
    },
    {
      label: "Fundamentals",
      href: "/market/fundamentals",
      badge: { label: "EOD", tone: "eod" },
    },
  ];

  return (
    <div className="space-y-6">
      <div className="space-y-4">
        <h1 className="text-[28px] leading-[1.15] font-medium tracking-[-0.015em] text-fg">
          Market
        </h1>
        <SubNavTabs items={tabs} ariaLabel="Market workspace" />
      </div>
      {children}
    </div>
  );
}
