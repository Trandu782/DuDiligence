import assert from "node:assert/strict";
import { test } from "node:test";

import type { components } from "../schema.ts";
import { isStrategyLabBetaEnabled } from "./feature.ts";
import {
  STRATEGY_LAB_ALLOCATION_AXIS_TIP,
  STRATEGY_LAB_ALLOCATION_DESCRIPTIONS,
  STRATEGY_LAB_ALLOCATION_PARAM_DESCRIPTIONS,
  STRATEGY_LAB_CASH_YIELD_DESCRIPTIONS,
  STRATEGY_LAB_FUNDING_AXIS_TIP,
  STRATEGY_LAB_FUNDING_DESCRIPTIONS,
  STRATEGY_LAB_GLOSSARY,
  STRATEGY_LAB_LOT_MODE_DESCRIPTIONS,
  STRATEGY_LAB_REBALANCE_AXIS_TIP,
  STRATEGY_LAB_REBALANCE_DESCRIPTIONS,
  STRATEGY_LAB_SECTION_DESCRIPTIONS,
  STRATEGY_LAB_SELL_COUNT_COLUMN,
  STRATEGY_LAB_SETUP_DESCRIPTIONS,
  STRATEGY_LAB_TREND_FILTER_DESCRIPTIONS,
  getAllocationDescription,
  getFundingDescription,
} from "./glossary.ts";
import {
  buildStrategyLabTakeaway,
  collectStrategyDiagnostics,
  formatVndCompact,
  getRebalanceTriggerHints,
  validateStrategyLegs,
} from "./helpers.ts";
import { STRATEGY_LAB_PRESETS } from "./presets.ts";

type StrategyLabSeriesResponse = components["schemas"]["StrategyLabSeriesResponse"];

function makeSeries(
  id: string,
  label: string,
  finalValueVnd: number,
  netProfitPct: number,
): StrategyLabSeriesResponse {
  return {
    id,
    label,
    dates: ["2024-01-02"],
    total_value_vnd: [finalValueVnd],
    invested_equity_vnd: [finalValueVnd],
    cash_vnd: [0],
    reserve_cash_vnd: [0],
    residual_cash_vnd: [0],
    cumulative_contributed_vnd: [100_000_000],
    twr_growth_100: [100],
    drawdown: [0],
    trade_count: 1,
    sell_count: 0,
    scheduled_rebalance_days: 0,
    rebalance_sell_days: 0,
    metrics: {
      total_budget_vnd: 100_000_000,
      total_invested_vnd: 100_000_000,
      final_value_vnd: finalValueVnd,
      net_profit_vnd: finalValueVnd - 100_000_000,
      net_profit_pct: netProfitPct,
      twr: netProfitPct,
      xirr: netProfitPct,
      annualized_volatility: 0.15,
      max_drawdown: -0.1,
      sharpe: 1.1,
      annual_turnover: 0.2,
      total_fees_vnd: 150_000,
      total_tax_vnd: 0,
      total_fees_and_tax_vnd: 150_000,
      cost_drag_pct: 0.0015,
      ending_reserve_cash_vnd: 0,
      ending_residual_cash_vnd: 0,
    },
  };
}

test("isStrategyLabBetaEnabled defaults true and respects false/0", () => {
  const prev = process.env.NEXT_PUBLIC_STRATEGY_LAB_BETA;
  try {
    delete process.env.NEXT_PUBLIC_STRATEGY_LAB_BETA;
    assert.equal(isStrategyLabBetaEnabled(), true);

    process.env.NEXT_PUBLIC_STRATEGY_LAB_BETA = "true";
    assert.equal(isStrategyLabBetaEnabled(), true);

    process.env.NEXT_PUBLIC_STRATEGY_LAB_BETA = "false";
    assert.equal(isStrategyLabBetaEnabled(), false);

    process.env.NEXT_PUBLIC_STRATEGY_LAB_BETA = "0";
    assert.equal(isStrategyLabBetaEnabled(), false);
  } finally {
    if (prev === undefined) {
      delete process.env.NEXT_PUBLIC_STRATEGY_LAB_BETA;
    } else {
      process.env.NEXT_PUBLIC_STRATEGY_LAB_BETA = prev;
    }
  }
});

test("all 5 presets are valid and non-empty", () => {
  assert.equal(STRATEGY_LAB_PRESETS.length, 5);
  assert.ok(
    STRATEGY_LAB_PRESETS.some((p) => p.id === "quality-value-dca-vs-ew"),
    "Quality-Value Factor DCA preset missing",
  );
  for (const preset of STRATEGY_LAB_PRESETS) {
    assert.ok(preset.id.length > 0);
    assert.ok(preset.title.length > 0);
    const check = validateStrategyLegs(preset.strategies);
    assert.equal(check.valid, true, `Preset ${preset.id} invalid: ${check.errors.join(", ")}`);
  }
});

test("glossary covers all required plain-English terms", () => {
  const keys = Object.keys(STRATEGY_LAB_GLOSSARY);
  assert.equal(keys.length, 10);
  assert.match(STRATEGY_LAB_GLOSSARY.quality_value_factor.tip, /45 days/);
  assert.match(STRATEGY_LAB_GLOSSARY.quality_value_factor.tip, /90 days/);
  for (const entry of Object.values(STRATEGY_LAB_GLOSSARY)) {
    assert.ok(entry.term.length > 0);
    assert.ok(entry.tip.length > 20);
  }
});

test("formatVndCompact formats billions, millions, and sub-million VND", () => {
  assert.equal(formatVndCompact(1_250_000_000), "1.25B VND");
  assert.equal(formatVndCompact(12_500_000_000), "12.5B VND");
  assert.equal(formatVndCompact(150_000_000), "150M VND");
  assert.equal(formatVndCompact(42_500_000), "42.5M VND");
  assert.equal(formatVndCompact(-500_000), "-500,000 VND");
});

test("validateStrategyLegs catches empty, duplicate ids, missing labels, and maxStrategies", () => {
  assert.equal(validateStrategyLegs([]).valid, false);
  assert.equal(
    validateStrategyLegs([
      { id: "a", label: "Leg A" },
      { id: "a", label: "Leg B" },
    ]).valid,
    false,
  );
  assert.equal(
    validateStrategyLegs([{ id: "a", label: "  " }]).valid,
    false,
  );
  assert.equal(
    validateStrategyLegs(
      [
        { id: "1", label: "One" },
        { id: "2", label: "Two" },
      ],
      1,
    ).valid,
    false,
  );
});

test("buildStrategyLabTakeaway compares top strategy against benchmark", () => {
  const s1 = makeSeries("s1", "Monthly DCA", 125_000_000, 0.25);
  const s2 = makeSeries("s2", "Lump Sum", 140_000_000, 0.4);
  const bench = makeSeries("vnindex", "VNINDEX", 115_000_000, 0.15);

  const msg = buildStrategyLabTakeaway([s1, s2], [bench]);
  assert.match(msg, /Lump Sum led at 140M VND \(40\.0% net\)/);
  assert.match(msg, /25\.0M VND ahead of VNINDEX/);
});

test("glossary covers all setup, funding, allocation, trend, rebalance, and section descriptions", () => {
  const setupKeys = [
    "tickers",
    "date_range",
    "total_budget",
    "lot_mode",
    "cash_yield",
    "benchmark",
  ] as const;
  for (const key of setupKeys) {
    assert.ok(STRATEGY_LAB_SETUP_DESCRIPTIONS[key].trim().length > 20, `Missing setup desc: ${key}`);
  }
  assert.ok(STRATEGY_LAB_LOT_MODE_DESCRIPTIONS.board_lot_100.trim().length > 10);
  assert.ok(STRATEGY_LAB_LOT_MODE_DESCRIPTIONS.fractional.trim().length > 10);
  assert.ok(STRATEGY_LAB_CASH_YIELD_DESCRIPTIONS.zero.trim().length > 10);
  assert.ok(STRATEGY_LAB_CASH_YIELD_DESCRIPTIONS.risk_free.trim().length > 10);

  const fundingIds = [
    "lump_sum",
    "fixed_dca",
    "contribute_underweight_dca",
    "dip_boosted_dca",
    "value_averaging",
  ] as const;
  assert.ok(STRATEGY_LAB_FUNDING_AXIS_TIP.trim().length > 20);
  for (const id of fundingIds) {
    assert.ok(STRATEGY_LAB_FUNDING_DESCRIPTIONS[id].trim().length > 20, `Missing funding desc: ${id}`);
  }

  const allocationIds = [
    "equal_weight",
    "min_variance",
    "max_sharpe",
    "inverse_volatility",
    "custom_weights",
    "momentum_top_k",
    "low_volatility_top_k",
    "quality_value_top_k",
  ] as const;
  assert.ok(STRATEGY_LAB_ALLOCATION_AXIS_TIP.trim().length > 20);
  for (const id of allocationIds) {
    assert.ok(
      STRATEGY_LAB_ALLOCATION_DESCRIPTIONS[id].trim().length > 20,
      `Missing allocation desc: ${id}`,
    );
  }
  assert.ok(STRATEGY_LAB_ALLOCATION_PARAM_DESCRIPTIONS.lookback_days.trim().length > 10);
  assert.ok(STRATEGY_LAB_ALLOCATION_PARAM_DESCRIPTIONS.top_k.trim().length > 10);

  const trendScopes = ["disabled", "benchmark", "per_stock"] as const;
  for (const scope of trendScopes) {
    assert.ok(
      STRATEGY_LAB_TREND_FILTER_DESCRIPTIONS[scope].trim().length > 20,
      `Missing trend desc: ${scope}`,
    );
  }

  const rebalanceModes = ["none", "calendar", "threshold_band"] as const;
  assert.ok(STRATEGY_LAB_REBALANCE_AXIS_TIP.trim().length > 20);
  for (const mode of rebalanceModes) {
    assert.ok(
      STRATEGY_LAB_REBALANCE_DESCRIPTIONS[mode].trim().length > 20,
      `Missing rebalance desc: ${mode}`,
    );
  }

  assert.ok(STRATEGY_LAB_SECTION_DESCRIPTIONS.quick_presets.trim().length > 20);
  assert.ok(STRATEGY_LAB_SECTION_DESCRIPTIONS.takeaway.trim().length > 20);
  assert.ok(STRATEGY_LAB_SECTION_DESCRIPTIONS.equity_chart.trim().length > 20);
  assert.ok(STRATEGY_LAB_SECTION_DESCRIPTIONS.cash_flow_chart.trim().length > 20);
  assert.ok(STRATEGY_LAB_SECTION_DESCRIPTIONS.drawdown_chart.trim().length > 20);
  assert.ok(STRATEGY_LAB_SECTION_DESCRIPTIONS.comparison_table.title.trim().length > 5);
  assert.ok(STRATEGY_LAB_SECTION_DESCRIPTIONS.comparison_table.subtitle.trim().length > 10);
  assert.ok(STRATEGY_LAB_SECTION_DESCRIPTIONS.comparison_table.tip.trim().length > 20);
});

test("getFundingDescription and getAllocationDescription prefer local glossary and fall back to API", () => {
  assert.equal(
    getFundingDescription("lump_sum", "API override"),
    STRATEGY_LAB_FUNDING_DESCRIPTIONS.lump_sum,
  );
  assert.equal(
    getFundingDescription("future_backend_schedule", "New API schedule description"),
    "New API schedule description",
  );
  assert.equal(getFundingDescription("unknown_schedule", null), "");

  assert.equal(
    getAllocationDescription("equal_weight", "API override"),
    STRATEGY_LAB_ALLOCATION_DESCRIPTIONS.equal_weight,
  );
  assert.equal(
    getAllocationDescription("future_backend_alloc", "New API allocation description"),
    "New API allocation description",
  );
  assert.equal(getAllocationDescription("unknown_alloc", undefined), "");
});

test("collectStrategyDiagnostics gathers per-strategy notes and detects identical zero-sell legs", () => {
  const s1: StrategyLabSeriesResponse = {
    ...makeSeries("dca_m", "DCA Monthly", 112_000_000, 0.12),
    sell_count: 0,
    rebalance_sell_days: 0,
    scheduled_rebalance_days: 5,
    warnings: ["Rebalance (calendar monthly) executed 0 active sells: new DCA cash deposits absorbed drift."],
  };
  const s2: StrategyLabSeriesResponse = {
    ...makeSeries("dca_q", "DCA Quarterly", 112_000_000, 0.12),
    sell_count: 0,
    rebalance_sell_days: 0,
    scheduled_rebalance_days: 1,
    warnings: ["Rebalance (calendar quarterly) executed 0 active sells: new DCA cash deposits absorbed drift."],
  };
  const s3: StrategyLabSeriesResponse = {
    ...makeSeries("ls", "Lump Sum", 120_000_000, 0.2),
    sell_count: 4,
    warnings: ["  "],
  };

  const diag = collectStrategyDiagnostics([s1, s2, s3]);
  assert.equal(diag.strategyNotes.length, 2);
  assert.equal(diag.strategyNotes[0]?.label, "DCA Monthly");
  assert.equal(diag.strategyNotes[1]?.label, "DCA Quarterly");
  assert.ok(diag.zeroSellIdenticalNote !== null);
  assert.match(diag.zeroSellIdenticalNote, /DCA Monthly and DCA Quarterly/);
  assert.match(diag.zeroSellIdenticalNote, /0 active sells/);
});

test("getRebalanceTriggerHints flags short date windows and contribute_underweight_dca", () => {
  assert.deepEqual(
    getRebalanceTriggerHints({
      fundingId: "fixed_dca",
      rebalMode: "calendar",
      rebalFrequency: "annual",
      start: "2024-01-02",
      end: "2024-06-28",
    }),
    ["Date range is shorter than 1 rebalance period — no post-inception rebalance will trigger."],
  );

  assert.deepEqual(
    getRebalanceTriggerHints({
      fundingId: "fixed_dca",
      rebalMode: "calendar",
      rebalFrequency: "quarterly",
      start: "2024-01-02",
      end: "2024-02-28",
    }),
    ["Date range is shorter than 1 rebalance period — no post-inception rebalance will trigger."],
  );

  assert.deepEqual(
    getRebalanceTriggerHints({
      fundingId: "fixed_dca",
      rebalMode: "calendar",
      rebalFrequency: "annual",
      start: "2023-01-02",
      end: "2024-06-28",
    }),
    [],
  );

  assert.deepEqual(
    getRebalanceTriggerHints({
      fundingId: "contribute_underweight_dca",
      rebalMode: "calendar",
      rebalFrequency: "monthly",
      start: "2023-01-02",
      end: "2024-06-28",
    }),
    ["Contribute-to-Underweight DCA never sells; active rebalance triggers will not trigger sells."],
  );

  assert.match(STRATEGY_LAB_SELL_COUNT_COLUMN.tip, /0\.1% VN sell tax/);
  assert.match(STRATEGY_LAB_REBALANCE_DESCRIPTIONS.calendar, /inflows absorb drift/);
});
