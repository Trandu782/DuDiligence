"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { ArrowUpRightIcon } from "@/components/ui/Icons";
import { isIntradayBetaEnabled } from "@/lib/intraday";
import { isStrategyLabBetaEnabled } from "@/lib/strategy-lab/feature";

type Health =
  | { kind: "loading" }
  | { kind: "ok"; status: string; service: string; version: string }
  | { kind: "error"; message: string };

interface HealthPayload {
  status: string;
  service: string;
  version: string;
}

interface WorkflowItem {
  href: string;
  title: string;
  description: string;
  beta?: boolean;
}

const WORKFLOWS: WorkflowItem[] = [
  {
    href: "/portfolio",
    title: "Portfolio",
    description:
      "Enter holdings, share counts, average cost, and cash once to feed every calculation.",
  },
  {
    href: "/pnl",
    title: "P&L",
    description:
      "Track unrealized profit and loss, sell-cost impact, and return versus VN-Index.",
  },
  {
    href: "/optimize",
    title: "Optimize",
    description:
      "Filter a ticker universe and compute the efficient frontier, Max Sharpe, and Min Variance mixes.",
  },
  {
    href: "/sector",
    title: "Sector",
    description:
      "Compare sector relative performance, market betas, and fundamental scorecards.",
  },
  {
    href: "/risk",
    title: "Risk",
    description:
      "Inspect drawdowns, VaR, CVaR, Sharpe, and correlation across up to four portfolios.",
  },
  {
    href: "/rebalance",
    title: "Rebalance",
    description:
      "Translate target weights into 100-share HOSE/HNX lot orders with brokerage fees and sell tax.",
  },
  ...(isStrategyLabBetaEnabled()
    ? [
        {
          href: "/strategy-lab",
          title: "Strategy Lab",
          beta: true,
          description:
            "Backtest rules-based factor, momentum, and DCA strategies across the V2 universe.",
        },
      ]
    : []),
  ...(isIntradayBetaEnabled()
    ? [
        {
          href: "/intraday",
          title: "Live Board",
          description:
            "Monitor real-time Vietnam market quotes, breadth, foreign flow, and 1-minute intraday charts.",
        },
      ]
    : []),
];

export default function HomePage() {
  const [health, setHealth] = useState<Health>({ kind: "loading" });

  useEffect(() => {
    let cancelled = false;

    async function load() {
      try {
        const response = await fetch("/api/v1/health", { cache: "no-store" });
        if (!response.ok) {
          throw new Error(`API responded with ${response.status}`);
        }
        const payload = (await response.json()) as HealthPayload;
        if (!cancelled) {
          setHealth({ kind: "ok", ...payload });
        }
      } catch (error) {
        if (!cancelled) {
          const message = error instanceof Error ? error.message : "Unknown error";
          setHealth({ kind: "error", message });
        }
      }
    }

    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <section className="space-y-8">
      <div className="space-y-3">
        <h1 className="text-[28px] leading-[1.15] font-medium tracking-[-0.015em] text-fg">
          DuDiligence
        </h1>
        <p className="max-w-2xl text-sm leading-6 text-fg-secondary">
          Quantitative portfolio optimization, risk analytics, and backtesting for Vietnamese equities across HOSE, HNX, and UPCoM.
        </p>
        <div className="flex items-center gap-2 pt-1 text-xs text-fg-muted">
          <span
            className={`h-1.5 w-1.5 shrink-0 rounded-full ${
              health.kind === "ok"
                ? "bg-positive"
                : health.kind === "error"
                  ? "bg-negative"
                  : "bg-fg-muted"
            }`}
            aria-hidden="true"
          />
          <span className="font-mono tabular-nums">
            {health.kind === "loading" && "API status: checking"}
            {health.kind === "ok" &&
              `API ${health.status} · ${health.service} v${health.version}`}
            {health.kind === "error" && `API unreachable: ${health.message}`}
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {WORKFLOWS.map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className="group flex flex-col justify-between rounded-xl border border-hairline bg-surface p-5 transition-colors duration-150 ease-unslop hover:border-strong hover:bg-raised/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-page"
          >
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2">
                  <h2 className="text-base font-medium text-fg">{item.title}</h2>
                  {item.beta && (
                    <Badge tone="accent" className="px-1.5 py-0.5 text-[10px] leading-none">
                      BETA
                    </Badge>
                  )}
                </div>
                <ArrowUpRightIcon
                  size={16}
                  className="shrink-0 text-fg-muted transition-colors duration-150 ease-unslop group-hover:text-fg"
                />
              </div>
              <p className="text-sm leading-5 text-fg-secondary">{item.description}</p>
            </div>
          </Link>
        ))}
      </div>
    </section>
  );
}
