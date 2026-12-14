import type { Metadata } from "next";
import Link from "next/link";

import { Disclaimer } from "@/components/Disclaimer";
import { SettingsBadge } from "@/components/SettingsBadge";
import { StrategyLabPage } from "@/components/strategy-lab/StrategyLabPage";
import { Badge } from "@/components/ui/Badge";
import { buttonClass } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { isStrategyLabBetaEnabled } from "@/lib/strategy-lab/feature";

export const metadata: Metadata = { title: "Strategy Lab" };

export default function StrategyLabRoute() {
  if (!isStrategyLabBetaEnabled()) {
    return (
      <section className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <h1 className="text-[28px] leading-[1.15] font-medium tracking-[-0.015em] text-fg">
              Strategy Lab
            </h1>
            <Badge tone="accent">BETA</Badge>
          </div>
          <SettingsBadge />
        </div>
        <Card className="space-y-3">
          <h2 className="text-base font-medium text-fg">Strategy Lab Beta is disabled</h2>
          <p className="text-sm text-fg-secondary">
            This feature is currently turned off in this environment (
            <code className="font-mono text-xs text-fg">NEXT_PUBLIC_STRATEGY_LAB_BETA</code>).
          </p>
          <div>
            <Link href="/optimize" className={buttonClass({ variant: "primary", size: "md" })}>
              Go to Optimize
            </Link>
          </div>
        </Card>
      </section>
    );
  }

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-[28px] leading-[1.15] font-medium tracking-[-0.015em] text-fg">
              Strategy Lab
            </h1>
            <Badge tone="accent">BETA</Badge>
          </div>
          <p className="max-w-3xl text-sm text-fg-secondary">
            Compare up to 6 real-VND cash-flow strategies side by side under Vietnamese brokerage
            fees, 0.1% sell tax, and optional 100-share board-lot rounding.
          </p>
        </div>
        <SettingsBadge />
      </div>
      <Disclaimer context="Strategy Lab backtests" />
      <StrategyLabPage />
    </section>
  );
}
