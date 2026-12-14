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

export interface StrategyDiagnosticNote {
  id: string;
  label: string;
  message: string;
}

export interface StrategyDiagnosticsSummary {
  strategyNotes: StrategyDiagnosticNote[];
  zeroSellIdenticalNote: string | null;
}

function formatLabelList(labels: readonly string[]): string {
  if (labels.length <= 1) return labels[0] ?? "";
  if (labels.length === 2) return `${labels[0]} and ${labels[1]}`;
  return `${labels.slice(0, -1).join(", ")}, and ${labels[labels.length - 1]}`;
}

/**
 * Collect per-strategy diagnostic notes and detect identical zero-sell outcomes.
 */
export function collectStrategyDiagnostics(
  strategies: readonly StrategyLabSeriesResponse[],
): StrategyDiagnosticsSummary {
  const strategyNotes: StrategyDiagnosticNote[] = [];
  for (const s of strategies) {
    for (const raw of s.warnings ?? []) {
      const message = raw.trim();
      if (message) {
        strategyNotes.push({ id: s.id, label: s.label, message });
      }
    }
  }

  const zeroSellStrategies = strategies.filter((s) => (s.sell_count ?? 0) === 0);
  const matchingLabels: string[] = [];
  if (zeroSellStrategies.length >= 2) {
    for (const s of zeroSellStrategies) {
      const hasMatch = zeroSellStrategies.some(
        (other) =>
          other !== s &&
          Math.abs(other.metrics.final_value_vnd - s.metrics.final_value_vnd) < 1 &&
          Math.abs(other.metrics.total_fees_and_tax_vnd - s.metrics.total_fees_and_tax_vnd) < 1,
      );
      if (hasMatch) {
        matchingLabels.push(s.label);
      }
    }
  }

  const zeroSellIdenticalNote =
    matchingLabels.length >= 2
      ? `${formatLabelList(matchingLabels)} produced identical final wealth and total costs because 0 active sells executed—new DCA inflows and/or 100-share lot rounding absorbed drift without triggering sells.`
      : null;

  return { strategyNotes, zeroSellIdenticalNote };
}

export interface RebalanceTriggerHintInput {
  fundingId: string;
  rebalMode: string;
  rebalFrequency?: string;
  start: string;
  end: string;
}

function parseIsoYearMonth(iso: string): { year: number; month: number } | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso.trim());
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  if (!Number.isFinite(year) || !Number.isFinite(month) || month < 1 || month > 12) {
    return null;
  }
  return { year, month };
}

/**
 * Return proactive inline helper notes for Rebalance Trigger edge cases.
 */
export function getRebalanceTriggerHints({
  fundingId,
  rebalMode,
  rebalFrequency,
  start,
  end,
}: RebalanceTriggerHintInput): string[] {
  const hints: string[] = [];
  if (rebalMode === "calendar" && start && end && start < end) {
    const startYm = parseIsoYearMonth(start);
    const endYm = parseIsoYearMonth(end);
    if (startYm && endYm) {
      const monthDiff = (endYm.year - startYm.year) * 12 + (endYm.month - startYm.month);
      if (
        (rebalFrequency === "annual" && monthDiff < 12) ||
        (rebalFrequency === "quarterly" && monthDiff < 3)
      ) {
        hints.push(
          "Date range is shorter than 1 rebalance period — no post-inception rebalance will trigger.",
        );
      }
    }
  }
  if (fundingId === "contribute_underweight_dca" && rebalMode !== "none") {
    hints.push(
      "Contribute-to-Underweight DCA never sells; active rebalance triggers will not trigger sells.",
    );
  }
  return hints;
}
