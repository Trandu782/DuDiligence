/**
 * Isolated BETA feature flag for Strategy Lab.
 *
 * Intentionally decoupled so the entire Strategy Lab feature can be toggled off
 * without touching core portfolio, optimize, or backtest flows.
 */

/** Check frontend feature flag (`NEXT_PUBLIC_STRATEGY_LAB_BETA !== "false"` and `!== "0"`). */
export function isStrategyLabBetaEnabled(): boolean {
  const raw = process.env.NEXT_PUBLIC_STRATEGY_LAB_BETA;
  return raw !== "false" && raw !== "0";
}
