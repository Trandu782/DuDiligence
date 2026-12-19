import type { Metadata } from "next";
import type { ReactNode } from "react";

import { SettingsBadge } from "@/components/SettingsBadge";
import { SubNavTabs, type SubNavTabItem } from "@/components/ui/SubNavTabs";

export const metadata: Metadata = { title: "Optimize" };

const OPTIMIZE_TABS: SubNavTabItem[] = [
  { label: "Optimize", href: "/optimize", exact: true },
  { label: "Risk", href: "/optimize/risk" },
];

export default function OptimizeLayout({ children }: { children: ReactNode }) {
  return (
    <div className="space-y-6">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-[28px] leading-[1.15] font-medium tracking-[-0.015em] text-fg">
            Optimize
          </h1>
          <SettingsBadge />
        </div>
        <SubNavTabs items={OPTIMIZE_TABS} ariaLabel="Optimize workspace" />
      </div>
      {children}
    </div>
  );
}
