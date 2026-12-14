/**
 * Typed API client for /api/v1/strategy-lab/options and /api/v1/strategy-lab/run.
 */

import type { components } from "../schema";
import { readApiErrorDetail } from "../api-error.ts";
import { dbBackendFetchInit, dbBackendHeaders } from "../db-backend";
import { getActiveSettings } from "../user-settings";

type Schemas = components["schemas"];

export type StrategyLabOptionsResponse = Schemas["StrategyLabOptionsResponse"];
export type StrategyLabRunRequest = Schemas["StrategyLabRunRequest"];
export type StrategyLabRunResponse = Schemas["StrategyLabRunResponse"];
export type StrategyLabSeriesResponse = Schemas["StrategyLabSeriesResponse"];
export type StrategyLabMetricsResponse = Schemas["StrategyLabMetricsResponse"];
export type StrategySpecRequest = Schemas["StrategySpecRequest"];

export async function fetchStrategyLabOptions(): Promise<StrategyLabOptionsResponse> {
  const res = await fetch("/api/v1/strategy-lab/options", {
    ...dbBackendFetchInit(),
    headers: { "Content-Type": "application/json", ...dbBackendHeaders() },
  });
  if (!res.ok) {
    throw new Error(await readApiErrorDetail(res));
  }
  return (await res.json()) as StrategyLabOptionsResponse;
}

export async function runStrategyLab(
  body: StrategyLabRunRequest,
): Promise<StrategyLabRunResponse> {
  const settings = getActiveSettings();
  const payload: StrategyLabRunRequest = settings
    ? {
        ...body,
        settings: {
          brokerage_fee_rate: settings.brokerageFeeRate,
          risk_free_rate: settings.riskFreeRate,
        },
      }
    : body;

  const res = await fetch("/api/v1/strategy-lab/run", {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json", ...dbBackendHeaders() },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await readApiErrorDetail(res));
  }
  return (await res.json()) as StrategyLabRunResponse;
}
