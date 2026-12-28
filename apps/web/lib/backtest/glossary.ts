/**
 * Plain-English labels, interpretations, `?` InfoTip copy, and takeaway builders
 * for the Out-of-Sample Backtesting (Beta · VN100) UI.
 */

import type { components } from "@/lib/schema";

export type BacktestResponse = components["schemas"]["BacktestResponse"];
export type BootstrapResponse = components["schemas"]["BootstrapResponse"];
export type BacktestSeriesResponse = components["schemas"]["BacktestSeriesResponse"];
export type CostMode = "net" | "gross";
export type BacktestMethodId = "chronological_split" | "walk_forward" | "block_bootstrap";

export const BACKTEST_HEADER_COPY = {
  title: "Out-of-sample reality check",
  badge: "Beta",
  subtitle:
    "See how these portfolio strategies would have performed on unseen market days, after Vietnamese trading fees and sell tax.",
  tip: "Standard optimization uses the same past window to both pick weights and measure performance (in-sample), which can over-fit lucky runs. Out-of-sample tests hide future days from the optimizer.",
} as const;

export const METHOD_TABS: ReadonlyArray<{
  id: BacktestMethodId;
  label: string;
  term: string;
  tip: string;
}> = [
  {
    id: "chronological_split",
    label: "Train / Test Split",
    term: "Chronological Split",
    tip: "Splits your timeline in chronological order (e.g., first 70% to pick weights, last 30% to grade them). Dates are never shuffled randomly so market regimes stay realistic.",
  },
  {
    id: "walk_forward",
    label: "Rolling Rebalance",
    term: "Walk-Forward",
    tip: "Simulates re-running the optimizer every quarter (or month) using only past data available up to that day, paying 0.15% brokerage fees and 0.1% sell tax at each rebalance.",
  },
  {
    id: "block_bootstrap",
    label: "Stress-Test Resampling",
    term: "Stationary Block Bootstrap",
    tip: "Builds 1,000 synthetic market paths by sampling multi-week historical chunks (keeping crash streaks and stock correlations intact) to show a realistic range from 5th-percentile worst case to 95th-percentile best case.",
  },
];

export interface MethodDetailContent {
  title: string;
  purpose: string;
  usage: string;
  example: string;
}

export const METHOD_DETAILS: Record<BacktestMethodId, MethodDetailContent> = {
  chronological_split: {
    title: "Train / Test Split (Chronological Split)",
    purpose:
      "Checks whether your portfolio mix only looked good because the optimizer memorized one lucky historical period (look-ahead bias & overfitting). By hiding the newest market days from the optimizer, it shows whether yesterday's \"best\" weights still work tomorrow.",
    usage:
      "Keep the default 70% / 30% split for a quick first sanity check on a 2–5 year window. Compare In-Sample Sharpe vs OOS Sharpe in the results table: a large drop means the optimizer chased past winners that did not repeat. Note: Because it only tests one final stretch of time, results still depend on whether those last few months were a bull run or a downturn.",
    example:
      "Think of studying with a practice exam vs. a real final exam. Suppose you have 3 years of Vietnamese stock data (e.g., HOSE or UPCoM). The optimizer studies only 2023–mid 2024 (first 70%) to pick stock weights (e.g., 25% FPT, 20% VCB...), then locks those weights and grades how that exact portfolio performed during mid 2024–2025 (last 30%) without peeking ahead.",
  },
  walk_forward: {
    title: "Rolling Rebalance (Walk-Forward)",
    purpose:
      "Tests how the strategy performs if you actually followed this tool in real life—updating your portfolio every few months and paying Vietnamese brokerage fees (0.15%) and sell tax (0.1%). It fixes the single-period luck problem of Train/Test Split and exposes hidden turnover (excessive buying and selling that eats into returns).",
    usage:
      "Start with Rolling mode, 252-day lookback (~1 year), and Quarterly (63-day) rebalancing to avoid high trading fees. Switch to Expanding mode if you want the optimizer to keep all older history instead of dropping old years, or Monthly (21-day) to see how faster trading hurts net returns after fees & tax. Look closely at whether your chosen strategy beats Buy & Hold (1/N) after fees.",
    example:
      "Think of adjusting your household budget every 3 months based on recent prices. On April 1, you look back at the past 1 year (252 trading days), pick the best weights, and hold them for 3 months (63 trading days). On July 1, you look at the newest 1 year of data, update your weights, pay fees/tax on the shares you actually buy or sell, and repeat across the whole timeline until today.",
  },
  block_bootstrap: {
    title: "Stress-Test Resampling (Stationary Block Bootstrap)",
    purpose:
      "History only happened one way. Instead of assuming stock returns follow a neat textbook bell curve, this test builds 1,000 alternative market timelines from real Vietnamese market chunks—keeping real-world crash streaks and moments when all stocks fall together—so you can see your median expectation and 5th-percentile worst-case risk.",
    usage:
      "Test either a Frontier mix from Optimize or any custom portfolio weights on the Risk or Optimize pages. Run with 1,000 paths and the default 20-day average block length (~1 trading month). Check the 5th-percentile worst Max Drawdown (to see if you could stomach a bad year) and Win rate vs 1/N (how often your mix beats a simple equal split).",
    example:
      "Think of shuffling weather weeks instead of individual random days. If you shuffle single days at random, a 2-week typhoon vanishes into sunny days. Instead, this test grabs random multi-week historical blocks (averaging 20 days long) across all your selected stocks at the same time—so if stocks crashed together during a bad month, that realistic stress stays intact—and stitches 1,000 synthetic 1-year futures to test your selected portfolio.",
  },
};

export const CONTROL_TIPS = {
  trainRatio:
    "Percentage of the timeline used to estimate weights (e.g., 70% means the first 70% fits the portfolio and the final 30% tests it unseen).",
  windowType:
    "Rolling uses only the most recent L days so the portfolio adapts to recent markets. Expanding uses all history from day 1 up to each rebalance.",
  lookbackDays:
    "Number of trading days (L) in each training window before a rebalance (252 days ≈ 1 year).",
  rebalanceDays:
    "How often (H) the optimizer re-solves weights and rebalances the portfolio (63 days ≈ quarterly, 21 days ≈ monthly).",
  numPaths:
    "How many synthetic market timelines to simulate (1,000 gives stable 5th and 95th percentile bounds).",
  expectedBlockLength:
    "Average length (b) of each sampled historical chunk in trading days (20 days ≈ 1 month preserves crash streaks).",
  horizonDays:
    "Length of each simulated future path in trading days (252 days ≈ 1 year).",
  seed: "Optional fixed number so you can reproduce the exact same random draw.",
  costMode:
    "Net deducts your brokerage fee on buys/sells plus Vietnam's 0.1% sell tax at every rebalance. Gross shows pure price performance before fees.",
} as const;

export const PORTFOLIOS_USED_COPY = {
  title: "Portfolios tested in this backtest",
  tip: "Shows the exact stock weights the optimizer chose for each strategy. Read-only for comparison; use 'Find my portfolio' above to apply a live portfolio with share rounding.",
  subtitles: {
    chronological_split:
      "Frozen weights fitted once on the training period and held untouched across the unseen test window.",
    walk_forward:
      "Weights updated at each rebalance date. Compare how often Max Sharpe swings vs. Min Variance.",
    block_bootstrap:
      "The fixed Frontier mix (w*) tested side-by-side against Equal Weight (1/N) across all simulated paths.",
  } satisfies Record<BacktestMethodId, string>,
  tips: {
    snapshotSelector:
      "Inspect the exact target weights chosen on a specific rebalance date, or view the average allocation across all rebalances.",
    weightTimeline:
      "100% stacked view of how target weights shifted across rebalance dates (top holdings shown individually; smaller positions grouped into Other).",
    hideZero:
      "Hide tickers that received 0.0% weight across all displayed strategies so you can focus on active holdings.",
    sectorBreakdown:
      "Combined weight per sector for your selected strategy and snapshot.",
  },
} as const;

export const METRIC_COLUMNS = [
  {
    key: "cagr",
    label: "Annual Return",
    sublabel: "CAGR",
    tip: "Compound Annual Growth Rate: the steady yearly return that would take 100 to the same ending value.",
  },
  {
    key: "vol",
    label: "Volatility",
    sublabel: "Yearly Swings",
    tip: "Annualized standard deviation of daily returns. Higher means wider day-to-day swings.",
  },
  {
    key: "sharpe",
    label: "Sharpe Ratio",
    sublabel: "Return per Risk",
    tip: "Excess return above the risk-free rate divided by volatility. Higher means better reward per unit of risk.",
  },
  {
    key: "max_drawdown",
    label: "Max Drawdown",
    sublabel: "Worst Drop",
    tip: "Largest peak-to-trough percentage drop during the out-of-sample period.",
  },
  {
    key: "turnover",
    label: "Annual Turnover",
    sublabel: "Trading Activity",
    tip: "Average fraction of the portfolio traded per year across rebalances.",
  },
  {
    key: "cost_drag",
    label: "Cost Drag",
    sublabel: "Fees & Tax",
    tip: "Total percentage of gross ending wealth consumed by brokerage fees and the 0.1% sell tax.",
  },
] as const;

function pct(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

export function buildBacktestTakeaway(
  result: BacktestResponse,
  goalId: string,
  costMode: CostMode,
): string {
  const focus =
    result.strategies.find((s) => s.id === goalId) ??
    result.strategies[0];
  const bh = result.baselines.find((b) => b.id === "buy_and_hold_equal");
  if (!focus) return "";

  const m = costMode === "net" ? focus.net_metrics : focus.gross_metrics;
  const costLabel = costMode === "net" ? "after fees & sell tax" : "before fees";

  const parts: string[] = [
    `Over ${result.oos_start} to ${result.oos_end} (${costLabel}), ${focus.label} delivered ${pct(m.cagr)}/yr (Sharpe ${m.sharpe.toFixed(2)}, worst drop ${pct(m.max_drawdown)}).`,
  ];

  if (bh) {
    const bm = costMode === "net" ? bh.net_metrics : bh.gross_metrics;
    const diff = m.cagr - bm.cagr;
    if (diff >= 0.002) {
      parts.push(
        `It outperformed Buy & Hold (1/N) by ${pct(diff)}/yr.`,
      );
    } else if (diff <= -0.002) {
      parts.push(
        `It trailed Buy & Hold (1/N) by ${pct(Math.abs(diff))}/yr.`,
      );
    } else {
      parts.push("It performed roughly in line with Buy & Hold (1/N).");
    }
  }

  if (
    result.method_id === "chronological_split" &&
    m.in_sample_sharpe !== null &&
    m.in_sample_sharpe !== undefined
  ) {
    const drop = m.in_sample_sharpe - m.sharpe;
    if (drop > 0.25) {
      parts.push(
        `Note: Sharpe dropped from ${m.in_sample_sharpe.toFixed(2)} in-sample to ${m.sharpe.toFixed(2)} out-of-sample, showing some historical over-fitting.`,
      );
    }
  }

  return parts.join(" ");
}

export function buildBootstrapTakeaway(result: BootstrapResponse): string {
  const winPct = Math.round(result.win_rate_vs_equal_weight * 100);
  const label = result.portfolio_label?.trim() || "your selected mix";
  return (
    `Across ${result.num_paths.toLocaleString()} simulated ${result.horizon_days}-day paths, ` +
    `${label} had a median return of ${pct(result.cagr.p50)}/yr ` +
    `(5th–95th range: ${pct(result.cagr.p5)} to ${pct(result.cagr.p95)}) ` +
    `and beat Equal Weight (1/N) on Sharpe ratio in ${winPct}% of paths.`
  );
}
