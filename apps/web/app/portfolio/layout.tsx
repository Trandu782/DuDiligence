import type { Metadata } from "next";
import type { ReactNode } from "react";

import { SettingsBadge } from "@/components/SettingsBadge";
import { SubNavTabs, type SubNavTabItem } from "@/components/ui/SubNavTabs";

export const metadata: Metadata = { title: "Portfolio" };

const PORTFOLIO_TABS: SubNavTabItem[] = [
  { label: "Holdings", href: "/portfolio", exact: true },
  { label: "P&L", href: "/portfolio/pnl" },
  { label: "Rebalance", href: "/portfolio/rebalance" },
];

export default function PortfolioLayout({ children }: { children: ReactNode }) {
  return (
    <div className="space-y-6">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-[28px] leading-[1.15] font-medium tracking-[-0.015em] text-fg">
            Portfolio
          </h1>
          <SettingsBadge />
        </div>
        <SubNavTabs items={PORTFOLIO_TABS} ariaLabel="Portfolio workspace" />
      </div>
      {children}
    </div>
  );
}
