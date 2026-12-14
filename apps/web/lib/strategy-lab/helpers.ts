/**
 * Pure formatting, validation, and takeaway helpers for Strategy Lab.
 */

import type { components } from "../schema";

type StrategySpecRequest = components["schemas"]["StrategySpecRequest"];
type StrategyLabSeriesResponse = components["schemas"]["StrategyLabSeriesResponse"];

/**
 * Format a VND amount into compact millions (M) or billions (B) for display.
 */
export function formatVndCompact(value: number): string {
  if (!Number.isFinite(value)) return "0 VND";
  const abs = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  if (abs >= 1_000_000_000) {
    const billions = abs / 1_000_000_000;
    return `${sign}${billions.toFixed(billions >= 10 ? 1 : 2)}B VND`;
  }
  if (abs >= 1_000_000) {
    const millions = abs / 1_000_000;
    return `${sign}${millions.toFixed(millions >= 100 ? 0 : 1)}M VND`;
  }
  return `${sign}${Math.round(abs).toLocaleString("en-US")} VND`;
}

export interface LegValidationResult {
  valid: boolean;
  errors: string[];
}

/**
 * Validate strategy legs before submitting a Strategy Lab run request.
 */
export function validateStrategyLegs(
  legs: readonly StrategySpecRequest[],
  maxStrategies = 6,
): LegValidationResult {
  const errors: string[] = [];
  if (legs.length === 0) {
    errors.push("Add at least 1 strategy leg.");
    return { valid: false, errors };
  }
  if (legs.length > maxStrategies) {
    errors.push(`At most ${maxStrategies} strategy legs can be compared at once.`);
  }

  const seenIds = new Set<string>();
  legs.forEach((leg, idx) => {
    const pos = idx + 1;
    if (!leg.id || !leg.id.trim()) {
      errors.push(`Leg ${pos} is missing an id.`);
    } else if (seenIds.has(leg.id)) {
      errors.push(`Duplicate strategy leg id "${leg.id}".`);
    } else {
      seenIds.add(leg.id);
    }
    if (!leg.label || !leg.label.trim()) {
      errors.push(`Leg ${pos} is missing a label.`);
    }
  });

  return { valid: errors.length === 0, errors };
}

/**
 * Build a concise plain-English takeaway comparing the top strategy leg vs. benchmark.
 */
export function buildStrategyLabTakeaway(
  strategies: readonly StrategyLabSeriesResponse[],
  baselines: readonly StrategyLabSeriesResponse[],
): string {
  if (strategies.length === 0) {
    return "Run a comparison to see how each strategy performs after Vietnamese fees and taxes.";
  }

  const top = [...strategies].sort(
    (a, b) => b.metrics.final_value_vnd - a.metrics.final_value_vnd,
  )[0];
  const benchmark = baselines[0];

  const topFinal = formatVndCompact(top.metrics.final_value_vnd);
  const topNetPct = (top.metrics.net_profit_pct * 100).toFixed(1);

  if (!benchmark) {
    return `${top.label} finished highest at ${topFinal} (${topNetPct}% net profit).`;
  }

  const diffVnd = top.metrics.final_value_vnd - benchmark.metrics.final_value_vnd;
  const diffSign = diffVnd >= 0 ? "ahead of" : "behind";
  const diffAbs = formatVndCompact(Math.abs(diffVnd));

  return `${top.label} led at ${topFinal} (${topNetPct}% net), finishing ${diffAbs} ${diffSign} ${benchmark.label}.`;
}
