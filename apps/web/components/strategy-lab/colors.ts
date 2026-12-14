import { CHART_COLORS } from "@/lib/chart-theme";

/** Distinct palette for up to 6 composed Strategy Lab legs. */
export const STRATEGY_SERIES_COLORS = [
  CHART_COLORS.selected,
  CHART_COLORS.minVariance,
  CHART_COLORS.tangency,
  CHART_COLORS.current,
  CHART_COLORS.capitalLine,
  CHART_COLORS.drawdown,
] as const;

export const CONTRIBUTED_CASH_COLOR = "#94a3b8";
export const BASELINE_COLORS = [
  CHART_COLORS.benchmark,
  "#a1a1aa",
] as const;

export function getSeriesColor(index: number, isBaseline = false): string {
  if (isBaseline) {
    return BASELINE_COLORS[index % BASELINE_COLORS.length];
  }
  return STRATEGY_SERIES_COLORS[index % STRATEGY_SERIES_COLORS.length];
}
