/**
 * One-click Strategy Lab comparison presets tailored for retail VN investors.
 */

import type { components } from "../schema";

type StrategySpecRequest = components["schemas"]["StrategySpecRequest"];

export interface StrategyLabPreset {
  id: string;
  title: string;
  subtitle: string;
  strategies: StrategySpecRequest[];
}

export const STRATEGY_LAB_PRESETS: readonly StrategyLabPreset[] = [
  {
    id: "lump-vs-dca-vs-dip",
    title: "Lump Sum vs. Monthly DCA vs. Dip-Boosted DCA",
    subtitle: "Equal Weight across all three funding schedules",
    strategies: [
      {
        id: "lump_sum_ew",
        label: "Lump Sum (Equal Weight)",
        funding: { id: "lump_sum", params: {} },
        allocation: { id: "equal_weight", params: {} },
        rebalance_trigger: { mode: "none", frequency: "quarterly", drift_band: 0.05 },
      },
      {
        id: "monthly_dca_ew",
        label: "Monthly DCA (Equal Weight)",
        funding: { id: "fixed_dca", params: { frequency: "monthly" } },
        allocation: { id: "equal_weight", params: {} },
        rebalance_trigger: { mode: "none", frequency: "quarterly", drift_band: 0.05 },
      },
      {
        id: "dip_boosted_dca_ew",
        label: "Dip-Boosted DCA (Equal Weight)",
        funding: {
          id: "dip_boosted_dca",
          params: {
            frequency: "monthly",
            base_share: 0.75,
            reserve_share: 0.25,
            drawdown_thresholds: [-0.08, -0.15],
            trigger_source: "benchmark",
            cooldown_days: 20,
          },
        },
        allocation: { id: "equal_weight", params: {} },
        rebalance_trigger: { mode: "none", frequency: "quarterly", drift_band: 0.05 },
      },
    ],
  },
  {
    id: "dca-rebalance-vs-quarterly",
    title: "DCA-Only Rebalancing vs. Quarterly Rebalancing",
    subtitle: "Equal Weight — highlights Vietnamese 0.1% sell-tax savings",
    strategies: [
      {
        id: "dca_underweight_ew",
        label: "DCA-Only (Contribute to Underweight)",
        funding: { id: "contribute_underweight_dca", params: { frequency: "monthly" } },
        allocation: { id: "equal_weight", params: {} },
        rebalance_trigger: { mode: "none", frequency: "quarterly", drift_band: 0.05 },
      },
      {
        id: "monthly_dca_quarterly_rebal",
        label: "Monthly DCA + Quarterly Rebalance",
        funding: { id: "fixed_dca", params: { frequency: "monthly" } },
        allocation: { id: "equal_weight", params: {} },
        rebalance_trigger: { mode: "calendar", frequency: "quarterly", drift_band: 0.05 },
      },
    ],
  },
  {
    id: "optimizer-showdown-dca",
    title: "Optimizer Showdown (Monthly DCA)",
    subtitle: "Equal Weight vs. Min Variance vs. Max Sharpe vs. Inverse Volatility",
    strategies: [
      {
        id: "dca_equal_weight",
        label: "Equal Weight",
        funding: { id: "fixed_dca", params: { frequency: "monthly" } },
        allocation: { id: "equal_weight", params: {} },
        rebalance_trigger: { mode: "calendar", frequency: "quarterly", drift_band: 0.05 },
      },
      {
        id: "dca_min_variance",
        label: "Min Variance",
        funding: { id: "fixed_dca", params: { frequency: "monthly" } },
        allocation: { id: "min_variance", params: { lookback_days: 252 } },
        rebalance_trigger: { mode: "calendar", frequency: "quarterly", drift_band: 0.05 },
      },
      {
        id: "dca_max_sharpe",
        label: "Max Sharpe",
        funding: { id: "fixed_dca", params: { frequency: "monthly" } },
        allocation: { id: "max_sharpe", params: { lookback_days: 252 } },
        rebalance_trigger: { mode: "calendar", frequency: "quarterly", drift_band: 0.05 },
      },
      {
        id: "dca_inverse_vol",
        label: "Inverse Volatility",
        funding: { id: "fixed_dca", params: { frequency: "monthly" } },
        allocation: { id: "inverse_volatility", params: { lookback_days: 126 } },
        rebalance_trigger: { mode: "calendar", frequency: "quarterly", drift_band: 0.05 },
      },
    ],
  },
  {
    id: "momentum-trend-vs-buy-hold",
    title: "Momentum + 200D Trend Filter vs. Buy & Hold",
    subtitle: "Lump Sum Top-5 6M Momentum with VNINDEX SMA-200 cash filter",
    strategies: [
      {
        id: "momentum_sma200",
        label: "Top-5 6M Momentum + SMA-200 Filter",
        funding: { id: "lump_sum", params: {} },
        allocation: { id: "momentum_top_k", params: { top_k: 5, lookback_days: 126 } },
        rebalance_trigger: { mode: "calendar", frequency: "monthly", drift_band: 0.05 },
        trend_filter: { enabled: true, scope: "benchmark", sma_window: 200, reallocate_cash: true },
      },
      {
        id: "buy_and_hold_ew",
        label: "Buy & Hold (Equal Weight)",
        funding: { id: "lump_sum", params: {} },
        allocation: { id: "equal_weight", params: {} },
        rebalance_trigger: { mode: "none", frequency: "quarterly", drift_band: 0.05 },
      },
    ],
  },
  {
    id: "quality-value-dca-vs-ew",
    title: "Quality-Value Factor DCA vs. Equal Weight DCA",
    subtitle: "Point-in-time Top-5 high ROE + low P/E (45/90-day reporting lag) vs. Equal Weight",
    strategies: [
      {
        id: "quality_value_dca",
        label: "Quality-Value Top-5 (Monthly DCA)",
        funding: { id: "fixed_dca", params: { frequency: "monthly" } },
        allocation: {
          id: "quality_value_top_k",
          params: {
            top_k: 5,
            value_metric: "pe",
            scoring: "rank",
            weighting: "equal",
          },
        },
        rebalance_trigger: { mode: "calendar", frequency: "quarterly", drift_band: 0.05 },
      },
      {
        id: "equal_weight_dca_baseline",
        label: "Equal Weight (Monthly DCA)",
        funding: { id: "fixed_dca", params: { frequency: "monthly" } },
        allocation: { id: "equal_weight", params: {} },
        rebalance_trigger: { mode: "calendar", frequency: "quarterly", drift_band: 0.05 },
      },
    ],
  },
];
