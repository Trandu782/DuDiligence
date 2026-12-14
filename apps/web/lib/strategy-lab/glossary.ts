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

export const STRATEGY_LAB_DISCLAIMERS = {
  survivorship:
    "Survivorship bias: Universe constituents and history filters use the current snapshot; delisted or dropped tickers may be excluded, potentially overstating historical returns.",
  adjustedPrice:
    "Adjusted-price approximation: Simulations use split/dividend-adjusted closing prices. Under VN 100-share board-lot mode, lot counts derived from adjusted prices approximate historical unadjusted prices. T+2 settlement, daily price limits, and intraday slippage are not modeled in Beta.",
} as const;
