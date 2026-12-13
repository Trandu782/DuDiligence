/**
 * Isolated BETA real-time intraday API client, types, and pure formatting/filter helpers.
 *
 * Intentionally decoupled from `apps/web/lib/api.ts` and `apps/web/lib/app-store.ts`
 * so the entire intraday feature can be toggled off or removed without touching any
 * official EOD analytics, portfolio, or backtest flows.
 */

import { readApiErrorDetail } from "./api-error.ts";

export type SessionPhase =
  | "PRE_OPEN"
  | "ATO"
  | "CONTINUOUS_AM"
  | "LUNCH_BREAK"
  | "CONTINUOUS_PM"
  | "ATC"
  | "CLOSED";

export type BoardSortField =
  | "symbol"
  | "effective_price"
  | "change"
  | "change_pct"
  | "total_volume"
  | "total_value"
  | "foreign_net_vol";

export type SortDirection = "asc" | "desc";

export interface IntradayQuote {
  symbol: string;
  exchange: string;
  sector: string | null;
  ref_price: number;
  ceiling_price: number;
  floor_price: number;
  last_price: number;
  effective_price: number;
  change: number;
  change_pct: number;
  matched_volume: number;
  total_volume: number;
  total_value: number;
  high_price: number;
  low_price: number;
  avg_price: number;
  foreign_buy_vol: number;
  foreign_sell_vol: number;
  foreign_net_vol: number;
  is_provisional: boolean;
  updated_at: string;
}

export interface MinuteBar {
  symbol: string;
  minute_ts: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  is_provisional: boolean;
}

export interface BreadthBlock {
  advancers: number;
  decliners: number;
  unchanged: number;
  ceiling_hits: number;
  floor_hits: number;
  total_tickers: number;
}

export interface LiquidityBlock {
  total_volume: number;
  total_value: number;
}

export interface ForeignFlowBlock {
  buy_volume: number;
  sell_volume: number;
  net_volume: number;
  estimated_net_value: number;
}

export interface SectorSummaryItem {
  sector: string;
  ticker_count: number;
  advancers: number;
  decliners: number;
  unchanged: number;
  avg_change_pct: number;
  total_volume: number;
  total_value: number;
}

export interface IntradayAnalyticsBlocks {
  breadth: BreadthBlock;
  liquidity: LiquidityBlock;
  foreign_flow: ForeignFlowBlock;
  sector_summary: SectorSummaryItem[];
}

export interface IntradayStatusResponse {
  enabled: boolean;
  session_phase: SessionPhase;
  provider_used: string | null;
  as_of: string | null;
  stale_seconds: number;
  ticker_count: number;
  is_provisional: boolean;
  error_count: number;
}

export interface IntradayBoardResponse {
  as_of: string | null;
  session_phase: SessionPhase;
  provider_used: string | null;
  is_provisional: boolean;
  stale_seconds: number;
  total_count: number;
  filtered_count: number;
  items: IntradayQuote[];
  blocks: IntradayAnalyticsBlocks;
}

export interface IntradayQuotesResponse {
  as_of: string | null;
  session_phase: SessionPhase;
  provider_used: string | null;
  is_provisional: boolean;
  stale_seconds: number;
  quotes: Record<string, IntradayQuote>;
  missing: string[];
}

export interface IntradayBarsResponse {
  symbol: string;
  session_phase: SessionPhase;
  as_of: string | null;
  bars: MinuteBar[];
}

export interface IntradayRefreshResponse {
  refreshed: boolean;
  cooldown_remaining_seconds: number;
  status: IntradayStatusResponse;
}

export interface IntradayBoardQuery {
  symbols?: string;
  sector?: string;
  exchange?: string;
  search?: string;
  sortBy?: BoardSortField;
  sortDir?: SortDirection;
}

/** Check frontend feature flag (`NEXT_PUBLIC_INTRADAY_BETA_ENABLED !== "false"`). */
export function isIntradayBetaEnabled(): boolean {
  return process.env.NEXT_PUBLIC_INTRADAY_BETA_ENABLED !== "false";
}

async function intradayRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
  });
  if (!response.ok) {
    throw new Error(await readApiErrorDetail(response));
  }
  return (await response.json()) as T;
}

export function fetchIntradayStatus(signal?: AbortSignal): Promise<IntradayStatusResponse> {
  return intradayRequest<IntradayStatusResponse>("/api/v1/intraday/status", { signal });
}

export function fetchIntradayBoard(
  query: IntradayBoardQuery = {},
  signal?: AbortSignal,
): Promise<IntradayBoardResponse> {
  const params = new URLSearchParams();
  if (query.symbols?.trim()) params.set("symbols", query.symbols.trim());
  if (query.sector?.trim()) params.set("sector", query.sector.trim());
  if (query.exchange?.trim()) params.set("exchange", query.exchange.trim());
  if (query.search?.trim()) params.set("search", query.search.trim());
  if (query.sortBy) params.set("sort_by", query.sortBy);
  if (query.sortDir) params.set("sort_dir", query.sortDir);
  const qs = params.toString();
  return intradayRequest<IntradayBoardResponse>(
    qs ? `/api/v1/intraday/board?${qs}` : "/api/v1/intraday/board",
    { signal },
  );
}

export function fetchIntradayQuotes(
  symbols: readonly string[],
  signal?: AbortSignal,
): Promise<IntradayQuotesResponse> {
  const normalized = symbols.map((s) => s.trim().toUpperCase()).filter(Boolean);
  const params = new URLSearchParams({ symbols: normalized.join(",") });
  return intradayRequest<IntradayQuotesResponse>(`/api/v1/intraday/quotes?${params.toString()}`, {
    signal,
  });
}

export function fetchIntradayBars(
  symbol: string,
  signal?: AbortSignal,
): Promise<IntradayBarsResponse> {
  const clean = encodeURIComponent(symbol.trim().toUpperCase());
  return intradayRequest<IntradayBarsResponse>(`/api/v1/intraday/bars/${clean}`, { signal });
}

export function triggerIntradayRefresh(signal?: AbortSignal): Promise<IntradayRefreshResponse> {
  return intradayRequest<IntradayRefreshResponse>("/api/v1/intraday/refresh", {
    method: "POST",
    signal,
  });
}

// ---------------------------------------------------------------------------
// Pure market-data normalization, formatting, and board filter/sort helpers
// ---------------------------------------------------------------------------

export type VnPriceTone = "ceiling" | "floor" | "up" | "down" | "ref";

const ACTIVE_PHASES = new Set<SessionPhase>(["ATO", "CONTINUOUS_AM", "CONTINUOUS_PM", "ATC"]);
const INTEGER_FMT = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

/**
 * Classify a quote into Vietnamese stock board color conventions:
 * - ceiling: purple/magenta (`effective_price >= ceiling_price > 0`)
 * - floor:   cyan/blue (`effective_price <= floor_price` and `floor_price > 0`)
 * - up:      green (`change > 0`)
 * - down:    red (`change < 0`)
 * - ref:     amber/yellow (`change === 0`)
 */
export function getPriceTone(
  quote: Pick<IntradayQuote, "effective_price" | "ceiling_price" | "floor_price" | "change">,
): VnPriceTone {
  if (quote.ceiling_price > 0 && quote.effective_price >= quote.ceiling_price) {
    return "ceiling";
  }
  if (quote.floor_price > 0 && quote.effective_price > 0 && quote.effective_price <= quote.floor_price) {
    return "floor";
  }
  if (quote.change > 0) return "up";
  if (quote.change < 0) return "down";
  return "ref";
}

export function isActiveSessionPhase(phase: SessionPhase): boolean {
  return ACTIVE_PHASES.has(phase);
}

/** Auto-polling only runs when user selected an interval, tab is visible, and session is active. */
export function shouldAutoPoll(params: {
  pollIntervalSeconds: number | null;
  sessionPhase: SessionPhase;
  isDocumentHidden: boolean;
}): boolean {
  if (params.pollIntervalSeconds === null || params.pollIntervalSeconds <= 0) {
    return false;
  }
  if (params.isDocumentHidden) {
    return false;
  }
  return isActiveSessionPhase(params.sessionPhase);
}

export function formatSessionPhase(phase: SessionPhase): string {
  switch (phase) {
    case "PRE_OPEN":
      return "Pre-Open";
    case "ATO":
      return "ATO Auction";
    case "CONTINUOUS_AM":
      return "Continuous AM";
    case "LUNCH_BREAK":
      return "Lunch Break";
    case "CONTINUOUS_PM":
      return "Continuous PM";
    case "ATC":
      return "ATC Auction";
    case "CLOSED":
      return "Closed";
  }
}

export function formatProviderLabel(provider: string | null | undefined): string {
  const key = (provider ?? "").trim().toLowerCase();
  if (!key) return "\u2014";
  if (key === "vps") return "VPS";
  if (key === "ssi_iboard" || key === "ssi") return "SSI";
  if (key === "vci") return "VCI";
  return key.toUpperCase();
}

export function formatVndPrice(value: number): string {
  if (!Number.isFinite(value) || value <= 0) return "\u2014";
  return INTEGER_FMT.format(Math.round(value));
}

export function formatSignedVnd(value: number): string {
  if (!Number.isFinite(value)) return "\u2014";
  const rounded = Math.round(value);
  if (rounded === 0) return "0";
  return rounded > 0 ? `+${INTEGER_FMT.format(rounded)}` : INTEGER_FMT.format(rounded);
}

/** Format a percentage point value (e.g. `1.75` -> `"+1.75%"`). */
export function formatSignedChangePct(value: number, digits = 2): string {
  if (!Number.isFinite(value)) return "\u2014";
  if (Math.abs(value) < 0.0005) return `${(0).toFixed(digits)}%`;
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(digits)}%`;
}

export function formatCompactShares(value: number): string {
  if (!Number.isFinite(value)) return "\u2014";
  const abs = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  if (abs >= 1_000_000_000) return `${sign}${(abs / 1_000_000_000).toFixed(2)}B`;
  if (abs >= 1_000_000) return `${sign}${(abs / 1_000_000).toFixed(2)}M`;
  if (abs >= 1_000) return `${sign}${(abs / 1_000).toFixed(1)}K`;
  return INTEGER_FMT.format(Math.round(value));
}

export function formatSignedCompactShares(value: number): string {
  if (!Number.isFinite(value)) return "\u2014";
  if (Math.round(value) === 0) return "0";
  const prefix = value > 0 ? "+" : "";
  return `${prefix}${formatCompactShares(value)}`;
}

export function formatCompactVndValue(value: number): string {
  if (!Number.isFinite(value)) return "\u2014";
  const abs = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  if (abs >= 1_000_000_000_000) return `${sign}${(abs / 1_000_000_000_000).toFixed(2)}T`;
  if (abs >= 1_000_000_000) return `${sign}${(abs / 1_000_000_000).toFixed(2)}B`;
  if (abs >= 1_000_000) return `${sign}${(abs / 1_000_000).toFixed(1)}M`;
  if (abs >= 1_000) return `${sign}${(abs / 1_000).toFixed(0)}K`;
  return INTEGER_FMT.format(Math.round(value));
}

export function formatIctTime(iso: string | null | undefined): string {
  if (!iso) return "\u2014";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Ho_Chi_Minh",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(parsed);
}

export function formatMinuteTick(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Ho_Chi_Minh",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(parsed);
}

export function filterAndSortBoardItems(
  items: readonly IntradayQuote[],
  options: {
    search?: string;
    sector?: string | null;
    exchange?: string | null;
    sortBy?: BoardSortField;
    sortDir?: SortDirection;
  },
): IntradayQuote[] {
  const searchNeedle = (options.search ?? "").trim().toLowerCase();
  const sectorFilter = (options.sector ?? "").trim().toLowerCase();
  const exchangeFilter = (options.exchange ?? "").trim().toUpperCase();
  const sortBy = options.sortBy ?? "total_value";
  const sortDir = options.sortDir ?? "desc";

  const filtered = items.filter((quote) => {
    if (exchangeFilter && exchangeFilter !== "ALL" && quote.exchange.toUpperCase() !== exchangeFilter) {
      return false;
    }
    if (sectorFilter && (quote.sector ?? "Unclassified").toLowerCase() !== sectorFilter) {
      return false;
    }
    if (searchNeedle) {
      const symMatch = quote.symbol.toLowerCase().includes(searchNeedle);
      const secMatch = (quote.sector ?? "").toLowerCase().includes(searchNeedle);
      if (!symMatch && !secMatch) return false;
    }
    return true;
  });

  const multiplier = sortDir === "asc" ? 1 : -1;
  return [...filtered].sort((a, b) => {
    if (sortBy === "symbol") {
      return a.symbol.localeCompare(b.symbol) * multiplier;
    }
    const diff = a[sortBy] - b[sortBy];
    if (diff !== 0) {
      return diff * multiplier;
    }
    return a.symbol.localeCompare(b.symbol) * multiplier;
  });
}

export type QuoteFlashDirection = "up" | "down";

/** Compare previous price snapshot against the latest board items to trigger subtle row flashes. */
export function detectQuoteFlashes(
  prevPrices: ReadonlyMap<string, number>,
  nextItems: readonly IntradayQuote[],
): Record<string, QuoteFlashDirection> {
  if (prevPrices.size === 0) return {};
  const flashes: Record<string, QuoteFlashDirection> = {};
  for (const quote of nextItems) {
    const previous = prevPrices.get(quote.symbol);
    if (previous === undefined || previous === quote.effective_price) {
      continue;
    }
    flashes[quote.symbol] = quote.effective_price > previous ? "up" : "down";
  }
  return flashes;
}
