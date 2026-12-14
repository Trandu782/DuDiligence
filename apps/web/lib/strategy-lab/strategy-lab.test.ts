import assert from "node:assert/strict";
import { test } from "node:test";

import type { components } from "../schema.ts";
import { isStrategyLabBetaEnabled } from "./feature.ts";
import { STRATEGY_LAB_GLOSSARY } from "./glossary.ts";
import {
  buildStrategyLabTakeaway,
  formatVndCompact,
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
