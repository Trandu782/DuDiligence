/**
 * Plain-English InfoTip explanations for Strategy Lab concepts and Vietnamese market rules.
 */

export interface StrategyLabGlossaryEntry {
  term: string;
  tip: string;
}

export const STRATEGY_LAB_GLOSSARY = {
  xirr_vs_twr: {
    term: "XIRR vs. TWR",
    tip: "XIRR measures your personal money-weighted return, including the exact dates and sizes of your DCA deposits. TWR (Time-Weighted Return) strips out deposit timing so you can compare strategies fairly on pure market skill.",
  },
  lot_carry_forward: {
    term: "VN 100-Share Lot Carry-Forward",
    tip: "HOSE, HNX, and UPCoM require orders in multiples of 100 shares. Any leftover cash too small to buy 100 shares stays in your residual cash balance and carries forward to the next deposit or rebalance.",
  },
  contribute_to_underweight: {
    term: "Contribute-to-Underweight DCA",
    tip: "Instead of selling winners (which triggers Vietnam's 0.1% sell tax plus brokerage fees), each new monthly deposit buys whichever stocks have drifted below their target weights.",
  },
  dip_boosted_dca: {
    term: "Dip-Boosted DCA",
    tip: "Keeps your regular monthly contribution, then deploys extra cash from your reserve whenever the benchmark drops past your drawdown threshold (for example, 8% below its recent peak).",
  },
  value_averaging: {
    term: "Value Averaging",
    tip: "Sets a target portfolio value path each month. You invest more when markets dip below the path and invest less (or hold cash) when markets surge ahead.",
  },
  momentum: {
    term: "Momentum",
    tip: "Ranks stocks by recent trailing performance (such as 6-month return) and concentrates into the top-performing names at each rebalance.",
  },
  low_volatility: {
    term: "Low-Volatility",
    tip: "Favors stocks with smaller daily price swings (inverse volatility or minimum variance), aiming for a smoother ride and shallower drawdowns.",
  },
  quality_value_factor: {
    term: "Quality-Value Factor (45/90-Day Lag)",
    tip: "Ranks stocks by high ROE and low positive P/E or P/B (excluding loss-makers when ranking P/E). To prevent look-ahead bias, Q1–Q3 financial ratios only become visible 45 days after quarter-end, and Q4/annual audited ratios only become visible 90 days after year-end.",
  },
  trend_filter: {
    term: "Trend Filter",
    tip: "Moves portfolio exposure to cash when the benchmark (e.g., VNINDEX) or individual stock falls below its long-term moving average (such as 200-day SMA) to reduce crash risk.",
  },
  survivorship_bias: {
    term: "Survivorship Bias",
    tip: "Backtests use stocks currently listed and available in the database, which excludes delisted or bankrupt companies and can make historical returns look slightly better than real life.",
  },
} as const satisfies Record<string, StrategyLabGlossaryEntry>;

export type StrategyLabMetricKey =
  | "total_invested_vnd"
  | "final_value_vnd"
  | "net_profit_vnd"
  | "net_profit_pct"
  | "xirr"
  | "twr"
  | "annualized_volatility"
  | "sharpe"
  | "max_drawdown"
  | "annual_turnover"
  | "total_fees_and_tax_vnd"
  | "cost_drag_pct";

export interface StrategyLabMetricColumn {
  key: StrategyLabMetricKey;
  label: string;
  sublabel: string;
  tip: string;
  format: "vnd" | "pct" | "signed_pct" | "ratio";
  higherIsBetter: boolean;
}

export const STRATEGY_LAB_METRIC_COLUMNS: readonly StrategyLabMetricColumn[] = [
  {
    key: "total_invested_vnd",
    label: "Total Invested",
    sublabel: "Deployed Cash",
    tip: "Total VND transferred from your reserve cash into the deployed portfolio over the simulation. Every strategy starts with the same total budget.",
    format: "vnd",
    higherIsBetter: true,
  },
  {
    key: "final_value_vnd",
    label: "Final Value",
    sublabel: "Total Wealth",
    tip: "Ending total wealth in VND, including equity holdings, residual lot-rounding cash, and any remaining reserve cash.",
    format: "vnd",
    higherIsBetter: true,
  },
  {
    key: "net_profit_vnd",
    label: "Net Profit",
    sublabel: "After Costs",
    tip: "Ending total wealth minus your starting total budget, net of Vietnamese brokerage fees and sell taxes.",
    format: "vnd",
    higherIsBetter: true,
  },
  {
    key: "net_profit_pct",
    label: "Net Profit %",
    sublabel: "On Total Budget",
    tip: "Net profit divided by the total starting budget. Shows cumulative percentage growth of your full budget.",
    format: "signed_pct",
    higherIsBetter: true,
  },
  {
    key: "xirr",
    label: "XIRR",
    sublabel: "Money-Weighted",
    tip: "Annualized internal rate of return accounting for the exact dates and sizes of your deposits into the deployed portfolio.",
    format: "signed_pct",
    higherIsBetter: true,
  },
  {
    key: "twr",
    label: "TWR",
    sublabel: "Time-Weighted",
    tip: "Annualized geometric return of the deployed portfolio with external deposits stripped out, so strategies can be compared fairly on timing-free performance.",
    format: "signed_pct",
    higherIsBetter: true,
  },
  {
    key: "annualized_volatility",
    label: "Volatility",
    sublabel: "Yearly Swings",
    tip: "Annualized standard deviation of daily TWR returns. Lower values mean a smoother ride.",
    format: "pct",
    higherIsBetter: false,
  },
  {
    key: "sharpe",
    label: "Sharpe",
    sublabel: "Return / Risk",
    tip: "Excess annualized TWR return above your risk-free rate divided by annualized volatility. Higher is better.",
    format: "ratio",
    higherIsBetter: true,
  },
  {
    key: "max_drawdown",
    label: "Max Drawdown",
    sublabel: "Peak to Trough",
    tip: "Worst percentage drop from a previous peak to a trough on the TWR cumulative wealth curve.",
    format: "pct",
    higherIsBetter: true,
  },
  {
    key: "annual_turnover",
    label: "Turnover",
    sublabel: "Yearly Trading",
    tip: "Annualized one-way traded value divided by average deployed portfolio value. Higher turnover generally creates more fees and sell tax.",
    format: "pct",
    higherIsBetter: false,
  },
  {
    key: "total_fees_and_tax_vnd",
    label: "Fees & Tax",
    sublabel: "Total Paid",
    tip: "Exact sum of Vietnamese brokerage fees (buys and sells) and 0.1% sell tax paid in VND over the simulation.",
    format: "vnd",
    higherIsBetter: false,
  },
  {
    key: "cost_drag_pct",
    label: "Cost Drag",
    sublabel: "% of Budget",
    tip: "Total brokerage fees and sell tax divided by the total starting budget.",
    format: "pct",
    higherIsBetter: false,
  },
] as const;

export const STRATEGY_LAB_SELL_COUNT_COLUMN = {
  label: "Sells",
  sublabel: "Active Orders",
  tip: "Number of active sell orders executed to rebalance or rotate holdings. 0 sells means new DCA inflows and/or 100-share lot rounding absorbed all weight drift (saving 0.1% VN sell tax), so different rebalance frequencies can yield identical results.",
} as const;

export const STRATEGY_LAB_DISCLAIMERS = {
  survivorship:
    "Survivorship bias: Universe constituents and history filters use the current snapshot; delisted or dropped tickers may be excluded, potentially overstating historical returns.",
  adjustedPrice:
    "Adjusted-price approximation: Simulations use split/dividend-adjusted closing prices. Under VN 100-share board-lot mode, lot counts derived from adjusted prices approximate historical unadjusted prices. T+2 settlement, daily price limits, and intraday slippage are not modeled in Beta.",
} as const;

/**
 * Plain-English explanations for Global Simulation Setup controls.
 */
export const STRATEGY_LAB_SETUP_DESCRIPTIONS = {
  tickers:
    "Your shared investment universe (up to 30 VN tickers). Every strategy runs on these exact same stocks for an apples-to-apples comparison.",
  date_range:
    "Historical backtest window. Lookback-based strategies (like Min Variance or Momentum) use prior price history before each rebalance date.",
  total_budget:
    "Total-Budget Parity: every strategy starts with this exact same VND pool. Lump Sum invests 100% on day 1, while DCA holds undeployed money in Reserve Cash.",
  lot_mode:
    "VN 100-Share Board Lot rounds orders to 100-share exchange lots and carries leftover cash forward in Residual Cash. Fractional allows continuous shares for idealized strategy comparison.",
  cash_yield:
    "Choose whether undeployed Reserve Cash and leftover Residual Cash earn 0% (idle) or daily interest at the risk-free rate configured in Settings.",
  benchmark:
    "Passive market index baseline, auto-simulated as both Lump Sum and Monthly DCA with zero fees or tax for fair comparison against your strategies.",
} as const;

export const STRATEGY_LAB_LOT_MODE_DESCRIPTIONS = {
  board_lot_100: "HOSE/HNX/UPCoM 100-share rounding; leftover cash carries forward in Residual Cash.",
  fractional: "Idealized continuous shares with no rounding leftover for pure strategy comparison.",
} as const;

export const STRATEGY_LAB_CASH_YIELD_DESCRIPTIONS = {
  zero: "Idle Reserve and Residual Cash earn 0% interest.",
  risk_free: "Reserve and Residual Cash accrue daily interest at your Settings risk-free rate.",
} as const;

/**
 * Axis 1: Funding Schedule plain-English explanations.
 */
export const STRATEGY_LAB_FUNDING_AXIS_TIP =
  "Controls when and how much VND transfers from Reserve Cash into your deployed portfolio.";

export const STRATEGY_LAB_FUNDING_DESCRIPTIONS = {
  lump_sum: "Deploys 100% of your total budget on the first trading day (Reserve Cash = 0).",
  fixed_dca:
    "Splits your budget into equal periodic contributions (weekly, biweekly, or monthly) from Reserve Cash.",
  contribute_underweight_dca:
    "Periodic DCA that directs each new deposit only to underweight stocks—rebalancing via inflows without selling (avoids VN 0.1% sell tax and sell brokerage fees).",
  dip_boosted_dca:
    "Combines regular periodic DCA with a tactical cash reserve that deploys extra tranches when the benchmark drops past drawdown thresholds.",
  value_averaging:
    "Follows a growing target portfolio value path—investing more when the portfolio lags the path and less (or pausing) when it runs ahead.",
} as const satisfies Record<string, string>;

/**
 * Axis 2: Allocation Strategy plain-English explanations.
 */
export const STRATEGY_LAB_ALLOCATION_AXIS_TIP =
  "Controls target portfolio weights across your tickers at each allocation or rebalance event, computed strictly causally using data up to t − 1 (no look-ahead bias).";

export const STRATEGY_LAB_ALLOCATION_DESCRIPTIONS = {
  equal_weight: "Allocates 1/N equally across all selected tickers.",
  min_variance:
    "Solves for the lowest-volatility portfolio using trailing covariance over the lookback window.",
  max_sharpe:
    "Targets the highest risk-adjusted return (tangency portfolio) using trailing returns, covariance, and your risk-free rate.",
  inverse_volatility:
    "Weights stocks proportionally to 1 / volatility, giving calmer stocks larger allocations.",
  custom_weights: "Uses fixed user-defined target weights normalized to 100%.",
  momentum_top_k:
    "Ranks tickers by trailing return over the lookback window (skipping the most recent month to avoid short-term reversal) and invests in the top K.",
  low_volatility_top_k:
    "Ranks tickers by lowest trailing volatility over the lookback window and invests in the calmest K.",
  quality_value_top_k:
    "Ranks tickers by high ROE and low positive P/E or P/B with realistic 45/90-day financial statement reporting lags.",
} as const satisfies Record<string, string>;

export const STRATEGY_LAB_ALLOCATION_PARAM_DESCRIPTIONS = {
  lookback_days: "Trailing trading days used to estimate historical returns, volatility, or covariance.",
  top_k: "Number of highest-ranked stocks held in the portfolio.",
} as const;

/**
 * Trend Filter Overlay plain-English explanations.
 */
export const STRATEGY_LAB_TREND_FILTER_DESCRIPTIONS = {
  disabled: "Always stays invested according to your allocation strategy (no moving-average exit).",
  benchmark:
    "Rotates the entire portfolio to Residual Cash whenever the benchmark closes below its SMA(window).",
  per_stock:
    "Rotates each individual stock to cash (or reallocates across remaining risk-on stocks) when that stock closes below its own SMA(window).",
} as const;

/**
 * Rebalance Trigger plain-English explanations.
 */
export const STRATEGY_LAB_REBALANCE_AXIS_TIP =
  "Controls when the engine is allowed to actively sell overweight stocks and buy underweight stocks back to target weights (incurring brokerage fees + 0.1% VN sell tax).";

export const STRATEGY_LAB_REBALANCE_DESCRIPTIONS = {
  none: "Never actively sells existing holdings to rebalance; new DCA inflows still deploy to underweight stocks.",
  calendar:
    "Actively rebalances back to target weights on a fixed schedule (Monthly, Quarterly, or Annual). On DCA days, new inflows absorb drift before any shares are sold; non-rebalance inflows deploy without selling.",
  threshold_band:
    "Actively rebalances only when any stock drifts beyond ±drift_band (e.g. 0.05 = ±5 percentage points) from its target weight.",
} as const satisfies Record<string, string>;

/**
 * Output card, chart, and section plain-English explanations.
 */
export const STRATEGY_LAB_SECTION_DESCRIPTIONS = {
  quick_presets:
    "Replaces your strategy slots with a ready-made comparison while keeping your tickers, date range, and budget.",
  takeaway:
    "Highlights the top strategy by ending total wealth vs. your benchmark, plus the highest XIRR, smallest max drawdown, and lowest total fee/tax drag.",
  equity_chart: STRATEGY_LAB_GLOSSARY.xirr_vs_twr.tip,
  cash_flow_chart:
    "Breaks down total wealth into three stacked buckets: Deployed Equity (stocks held), Residual Cash (leftover from 100-share lot rounding or trend-filter exits), and Reserve Cash (waiting for scheduled DCA or dip triggers).",
  drawdown_chart:
    "Measures peak-to-trough losses on the Time-Weighted Return (TWR) curve, stripping out DCA deposits so market losses aren't masked by new incoming cash.",
  comparison_table: {
    title: "Performance & Cost Comparison",
    subtitle: "Click any column header to sort; hover ? for plain-English definitions",
    tip: STRATEGY_LAB_GLOSSARY.xirr_vs_twr.tip,
  },
} as const;

/**
 * Resolve a short plain-English description for a funding schedule,
 * preferring the local glossary and falling back to any API-returned description.
 */
export function getFundingDescription(fundingId: string, apiDescription?: string | null): string {
  const local = STRATEGY_LAB_FUNDING_DESCRIPTIONS[fundingId as keyof typeof STRATEGY_LAB_FUNDING_DESCRIPTIONS];
  if (local) return local;
  return apiDescription?.trim() || "";
}

/**
 * Resolve a short plain-English description for an allocation strategy,
 * preferring the local glossary and falling back to any API-returned description.
 */
export function getAllocationDescription(allocationId: string, apiDescription?: string | null): string {
  const local =
    STRATEGY_LAB_ALLOCATION_DESCRIPTIONS[allocationId as keyof typeof STRATEGY_LAB_ALLOCATION_DESCRIPTIONS];
  if (local) return local;
  return apiDescription?.trim() || "";
}
