import assert from "node:assert/strict";
import { test } from "node:test";

import {
  detectQuoteFlashes,
  filterAndSortBoardItems,
  formatCompactShares,
  formatCompactVndValue,
  formatIctTime,
  formatMinuteTick,
  formatProviderLabel,
  formatSessionPhase,
  formatSignedChangePct,
  formatSignedCompactShares,
  formatSignedVnd,
  formatVndPrice,
  getPriceTone,
  isIntradayBetaEnabled,
  shouldAutoPoll,
  type IntradayQuote,
} from "./intraday.ts";

function makeQuote(overrides: Partial<IntradayQuote> = {}): IntradayQuote {
  return {
    symbol: "VCB",
    exchange: "HOSE",
    sector: "Banks",
    ref_price: 50000,
    ceiling_price: 53500,
    floor_price: 46500,
    last_price: 51000,
    effective_price: 51000,
    change: 1000,
    change_pct: 2.0,
    matched_volume: 1000,
    total_volume: 2_000_000,
    total_value: 102_000_000_000,
    high_price: 51500,
    low_price: 50000,
    avg_price: 51000,
    foreign_buy_vol: 300_000,
    foreign_sell_vol: 100_000,
    foreign_net_vol: 200_000,
    is_provisional: true,
    updated_at: "2026-11-25T10:15:00+07:00",
    ...overrides,
  };
}

test("isIntradayBetaEnabled gates on NEXT_PUBLIC_INTRADAY_BETA_ENABLED !== 'false'", () => {
  const prev = process.env.NEXT_PUBLIC_INTRADAY_BETA_ENABLED;
  try {
    delete process.env.NEXT_PUBLIC_INTRADAY_BETA_ENABLED;
    assert.equal(isIntradayBetaEnabled(), true);

    process.env.NEXT_PUBLIC_INTRADAY_BETA_ENABLED = "true";
    assert.equal(isIntradayBetaEnabled(), true);

    process.env.NEXT_PUBLIC_INTRADAY_BETA_ENABLED = "false";
    assert.equal(isIntradayBetaEnabled(), false);
  } finally {
    if (prev === undefined) {
      delete process.env.NEXT_PUBLIC_INTRADAY_BETA_ENABLED;
    } else {
      process.env.NEXT_PUBLIC_INTRADAY_BETA_ENABLED = prev;
    }
  }
});

test("getPriceTone follows Vietnamese stock board color conventions", () => {
  assert.equal(
    getPriceTone(makeQuote({ effective_price: 53500, ceiling_price: 53500, change: 3500 })),
    "ceiling",
  );
  assert.equal(
    getPriceTone(makeQuote({ effective_price: 46500, floor_price: 46500, change: -3500 })),
    "floor",
  );
  assert.equal(getPriceTone(makeQuote({ effective_price: 51000, change: 1000 })), "up");
  assert.equal(getPriceTone(makeQuote({ effective_price: 49000, change: -1000 })), "down");
  assert.equal(getPriceTone(makeQuote({ effective_price: 50000, change: 0 })), "ref");
  // Floor guard: zero price with zero floor_price should not classify as floor
  assert.equal(
    getPriceTone(makeQuote({ effective_price: 0, floor_price: 0, ceiling_price: 0, change: 0 })),
    "ref",
  );
});

test("shouldAutoPoll pauses when hidden, user-paused, or outside active sessions", () => {
  assert.equal(
    shouldAutoPoll({
      pollIntervalSeconds: 5,
      sessionPhase: "CONTINUOUS_AM",
      isDocumentHidden: false,
    }),
    true,
  );
  assert.equal(
    shouldAutoPoll({
      pollIntervalSeconds: 15,
      sessionPhase: "ATO",
      isDocumentHidden: false,
    }),
    true,
  );
  assert.equal(
    shouldAutoPoll({
      pollIntervalSeconds: 5,
      sessionPhase: "CONTINUOUS_PM",
      isDocumentHidden: true,
    }),
    false,
  );
  assert.equal(
    shouldAutoPoll({
      pollIntervalSeconds: null,
      sessionPhase: "ATC",
      isDocumentHidden: false,
    }),
    false,
  );
  for (const phase of ["PRE_OPEN", "LUNCH_BREAK", "CLOSED"] as const) {
    assert.equal(
      shouldAutoPoll({
        pollIntervalSeconds: 5,
        sessionPhase: phase,
        isDocumentHidden: false,
      }),
      false,
    );
  }
});

test("intraday formatters format prices, percentages, shares, VND values, and ICT time", () => {
  assert.equal(formatVndPrice(49500), "49,500");
  assert.equal(formatVndPrice(0), "\u2014");
  assert.equal(formatSignedVnd(850), "+850");
  assert.equal(formatSignedVnd(-850), "-850");
  assert.equal(formatSignedVnd(0), "0");

  assert.equal(formatSignedChangePct(1.75), "+1.75%");
  assert.equal(formatSignedChangePct(-2.5), "-2.50%");
  assert.equal(formatSignedChangePct(0), "0.00%");

  assert.equal(formatCompactShares(2_750_000), "2.75M");
  assert.equal(formatCompactShares(15_400), "15.4K");
  assert.equal(formatSignedCompactShares(200_000), "+200.0K");
  assert.equal(formatSignedCompactShares(-1_500_000), "-1.50M");
  assert.equal(formatSignedCompactShares(0), "0");

  assert.equal(formatCompactVndValue(9_850_000_000_000), "9.85T");
  assert.equal(formatCompactVndValue(132_550_000_000), "132.55B");

  assert.equal(formatSessionPhase("CONTINUOUS_AM"), "Continuous AM");
  assert.equal(formatSessionPhase("LUNCH_BREAK"), "Lunch Break");
  assert.equal(formatProviderLabel("vps"), "VPS");
  assert.equal(formatProviderLabel("ssi_iboard"), "SSI");
  assert.equal(formatProviderLabel("vci"), "VCI");
  assert.equal(formatProviderLabel(null), "\u2014");

  assert.equal(formatIctTime("2026-11-25T10:15:30+07:00"), "10:15:30");
  assert.equal(formatMinuteTick("2026-11-25T10:15:00+07:00"), "10:15");
});

test("filterAndSortBoardItems filters by search/sector/exchange and sorts cleanly", () => {
  const items: IntradayQuote[] = [
    makeQuote({
      symbol: "VCB",
      exchange: "HOSE",
      sector: "Banks",
      change_pct: 1.5,
      total_value: 99_000_000_000,
    }),
    makeQuote({
      symbol: "FPT",
      exchange: "HOSE",
      sector: "Technology",
      change_pct: -1.2,
      total_value: 128_000_000_000,
    }),
    makeQuote({
      symbol: "PVS",
      exchange: "HNX",
      sector: "Oil & Gas",
      change_pct: 3.1,
      total_value: 20_600_000_000,
    }),
  ];

  assert.deepEqual(
    filterAndSortBoardItems(items, { sortBy: "total_value", sortDir: "desc" }).map((q) => q.symbol),
    ["FPT", "VCB", "PVS"],
  );
  assert.deepEqual(
    filterAndSortBoardItems(items, {
      exchange: "HOSE",
      sortBy: "change_pct",
      sortDir: "desc",
    }).map((q) => q.symbol),
    ["VCB", "FPT"],
  );
  assert.deepEqual(
    filterAndSortBoardItems(items, { sector: "Oil & Gas" }).map((q) => q.symbol),
    ["PVS"],
  );
  assert.deepEqual(
    filterAndSortBoardItems(items, { search: "tech" }).map((q) => q.symbol),
    ["FPT"],
  );
  assert.deepEqual(
    filterAndSortBoardItems(items, { sortBy: "symbol", sortDir: "asc" }).map((q) => q.symbol),
    ["FPT", "PVS", "VCB"],
  );
});

test("detectQuoteFlashes detects directional price updates across polls", () => {
  const initial = detectQuoteFlashes(new Map(), [makeQuote({ symbol: "VCB", effective_price: 50000 })]);
  assert.deepEqual(initial, {});

  const prev = new Map<string, number>([
    ["VCB", 50000],
    ["FPT", 120000],
    ["PVS", 40000],
  ]);
  const flashes = detectQuoteFlashes(prev, [
    makeQuote({ symbol: "VCB", effective_price: 50500 }),
    makeQuote({ symbol: "FPT", effective_price: 119000 }),
    makeQuote({ symbol: "PVS", effective_price: 40000 }),
  ]);
  assert.deepEqual(flashes, { VCB: "up", FPT: "down" });
});
