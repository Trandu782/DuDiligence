import assert from "node:assert/strict";
import { test } from "node:test";

import {
  CANONICAL_INDEX_CODES,
  computeVirtualWindow,
  detectIndexFlashes,
  detectQuoteFlashes,
  filterAndSortBoardItems,
  filterAndSortIndexedBoardItems,
  formatCompactShares,
  formatCompactVndValue,
  formatIctTime,
  formatIndexPoints,
  formatMinuteTick,
  formatProviderLabel,
  formatSessionPhase,
  formatSignedChangePct,
  formatSignedCompactShares,
  formatSignedIndexPoints,
  formatSignedVnd,
  formatVndPrice,
  getPriceTone,
  indexIntradayQuotes,
  isIntradayBetaEnabled,
  sanitizeBoardExchangeFilter,
  sanitizeVisibleIndices,
  selectIntradayHeatmapItems,
  shouldAutoPoll,
  type IntradayIndexQuote,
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
      exchange: "UPCOM",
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
  const withHighLow: IntradayQuote[] = [
    makeQuote({ symbol: "VCB", high_price: 52000, low_price: 49500 }),
    makeQuote({ symbol: "FPT", high_price: 130000, low_price: 125000 }),
    makeQuote({ symbol: "PVS", high_price: 41000, low_price: 38000 }),
  ];
  assert.deepEqual(
    filterAndSortBoardItems(withHighLow, { sortBy: "high_price", sortDir: "desc" }).map(
      (q) => q.symbol,
    ),
    ["FPT", "VCB", "PVS"],
  );
  assert.deepEqual(
    filterAndSortBoardItems(withHighLow, { sortBy: "low_price", sortDir: "asc" }).map(
      (q) => q.symbol,
    ),
    ["PVS", "VCB", "FPT"],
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

test("indexIntradayQuotes and filterAndSortIndexedBoardItems match case-insensitive search and Unclassified sectors", () => {
  const indexed = indexIntradayQuotes([
    makeQuote({ symbol: "VCB", exchange: "hose", sector: "Banks", total_value: 50_000 }),
    makeQuote({ symbol: "ABC", exchange: "UPCOM", sector: null, total_value: 90_000 }),
  ]);

  assert.deepEqual(
    filterAndSortIndexedBoardItems(indexed, { search: "vcb" }).map((q) => q.symbol),
    ["VCB"],
  );
  assert.deepEqual(
    filterAndSortIndexedBoardItems(indexed, { sector: "Unclassified" }).map((q) => q.symbol),
    ["ABC"],
  );
  assert.deepEqual(
    filterAndSortIndexedBoardItems(indexed, { exchange: "HOSE" }).map((q) => q.symbol),
    ["VCB"],
  );
});

test("filterAndSortIndexedBoardItems uses word-prefix matching for sector and company_name without mid-word false positives", () => {
  const indexed = indexIntradayQuotes([
    makeQuote({
      symbol: "VIC",
      exchange: "HOSE",
      sector: "Real Estate",
      company_name: "Vingroup Joint Stock Company",
      total_value: 10_000,
    }),
    makeQuote({
      symbol: "VICI",
      exchange: "HOSE",
      sector: "Real Estate",
      company_name: "Example Holdings",
      total_value: 99_000,
    }),
    makeQuote({
      symbol: "SSI",
      exchange: "HOSE",
      sector: "Financial Services",
      company_name: "SSI Securities Corporation",
      total_value: 80_000,
    }),
    makeQuote({
      symbol: "GEX",
      exchange: "HOSE",
      sector: "Industrial Goods & Services",
      company_name: "Gelex Group Joint Stock Company",
      total_value: 70_000,
    }),
    makeQuote({
      symbol: "PVS",
      exchange: "HOSE",
      sector: "Oil & Gas",
      company_name: "PetroVietnam Technical Services",
      total_value: 60_000,
    }),
    makeQuote({
      symbol: "FPT",
      exchange: "HOSE",
      sector: "Technology",
      company_name: "FPT Corporation",
      total_value: 120_000,
    }),
  ]);

  // "VIC" must not match "Ser-vic-es" in sectors or company names; exact ticker ranks first
  assert.deepEqual(
    filterAndSortIndexedBoardItems(indexed, { search: "VIC" }).map((q) => q.symbol),
    ["VIC", "VICI"],
  );

  // "VIC" against only VIC, SSI, GEX, PVS returns solely VIC
  const withoutVici = indexed.filter((entry) => entry.quote.symbol !== "VICI");
  assert.deepEqual(
    filterAndSortIndexedBoardItems(withoutVici, { search: "VIC" }).map((q) => q.symbol),
    ["VIC"],
  );

  // Word-prefix matching still matches sector prefixes and multi-token queries
  assert.deepEqual(
    filterAndSortIndexedBoardItems(indexed, { search: "tech" }).map((q) => q.symbol),
    ["FPT", "PVS"],
  );
  assert.deepEqual(
    filterAndSortIndexedBoardItems(withoutVici, { search: "real est" }).map((q) => q.symbol),
    ["VIC"],
  );

  // Company name word-prefix match finds VIC via "vingroup"
  assert.deepEqual(
    filterAndSortIndexedBoardItems(indexed, { search: "vingroup" }).map((q) => q.symbol),
    ["VIC"],
  );
});

test("computeVirtualWindow bounds visible rows and spacer heights for large boards", () => {
  assert.deepEqual(
    computeVirtualWindow({
      totalCount: 0,
      scrollTop: 0,
      viewportHeight: 640,
      rowHeight: 45,
      overscan: 8,
    }),
    { startIndex: 0, endIndex: 0, topSpacerHeight: 0, bottomSpacerHeight: 0 },
  );

  // Top of a 1,656-row board
  const top = computeVirtualWindow({
    totalCount: 1656,
    scrollTop: 0,
    viewportHeight: 640,
    rowHeight: 45,
    overscan: 8,
  });
  assert.equal(top.startIndex, 0);
  assert.equal(top.endIndex, 23); // ceil(640 / 45) = 15 visible + 8 overscan
  assert.equal(top.topSpacerHeight, 0);
  assert.equal(top.bottomSpacerHeight, (1656 - 23) * 45);

  // Mid-scroll
  const mid = computeVirtualWindow({
    totalCount: 1656,
    scrollTop: 4500, // row 100
    viewportHeight: 640,
    rowHeight: 45,
    overscan: 8,
  });
  assert.equal(mid.startIndex, 92);
  assert.equal(mid.endIndex, 123);
  assert.equal(mid.topSpacerHeight, 92 * 45);
  assert.equal(mid.bottomSpacerHeight, (1656 - 123) * 45);

  // Overscrolled past end clamps cleanly without negative spacer heights
  const bottom = computeVirtualWindow({
    totalCount: 1656,
    scrollTop: 999_999,
    viewportHeight: 640,
    rowHeight: 45,
    overscan: 8,
  });
  assert.equal(bottom.endIndex, 1656);
  assert.equal(bottom.bottomSpacerHeight, 0);
  assert.ok(bottom.startIndex > 1600);
});

test("index formatters, flash detection, and visible index sanitization", () => {
  assert.equal(formatIndexPoints(1662.02), "1,662.02");
  assert.equal(formatIndexPoints(0), "\u2014");
  assert.equal(formatSignedIndexPoints(1.92), "+1.92");
  assert.equal(formatSignedIndexPoints(-3.45), "-3.45");
  assert.equal(formatSignedIndexPoints(0), "0.00");

  assert.deepEqual([...CANONICAL_INDEX_CODES], ["VNINDEX", "VN30", "UPCOMINDEX"]);
  assert.deepEqual(sanitizeVisibleIndices(null), ["VNINDEX", "VN30"]);
  assert.deepEqual(sanitizeVisibleIndices([]), ["VNINDEX", "VN30"]);
  assert.deepEqual(sanitizeVisibleIndices(["UPCOMINDEX", "BAD", "vn30"]), ["VN30", "UPCOMINDEX"]);
  assert.deepEqual(sanitizeVisibleIndices(["VNINDEX", "HNXINDEX", "UPCOMINDEX"]), [
    "VNINDEX",
    "UPCOMINDEX",
  ]);
  assert.deepEqual(sanitizeVisibleIndices(["HNXINDEX"]), ["VNINDEX", "VN30"]);

  assert.equal(sanitizeBoardExchangeFilter("ALL", ["ALL", "HOSE", "UPCOM"]), "ALL");
  assert.equal(sanitizeBoardExchangeFilter("HOSE", ["ALL", "HOSE", "UPCOM"]), "HOSE");
  assert.equal(sanitizeBoardExchangeFilter("upcom", ["ALL", "HOSE", "UPCOM"]), "UPCOM");
  assert.equal(sanitizeBoardExchangeFilter("HNX", ["ALL", "HOSE", "UPCOM"]), "ALL");
  assert.equal(sanitizeBoardExchangeFilter("hnx", ["ALL", "HOSE", "UPCOM"]), "ALL");

  const makeIdx = (code: string, value: number): IntradayIndexQuote => ({
    code,
    name: code,
    exchange: "HOSE",
    value,
    ref_value: value,
    change: 0,
    change_pct: 0,
    high: value,
    low: value,
    total_volume: 0,
    total_value: 0,
    advancers: 0,
    decliners: 0,
    unchanged: 0,
    is_provisional: true,
    updated_at: "2026-12-14T10:00:00+07:00",
  });

  const prev = new Map<string, number>([
    ["VNINDEX", 1660.0],
    ["VN30", 1760.0],
    ["UPCOMINDEX", 119.2],
  ]);
  assert.deepEqual(
    detectIndexFlashes(prev, [
      makeIdx("VNINDEX", 1662.02),
      makeIdx("VN30", 1758.5),
      makeIdx("UPCOMINDEX", 119.2),
    ]),
    { VNINDEX: "up", VN30: "down" },
  );
});

test("selectIntradayHeatmapItems handles top100, vn30 fallback, and sizeBy total_value", () => {
  // 1. top100 excludes null/zero/negative market_cap, sorts desc cap then asc symbol, caps at 100
  const many: IntradayQuote[] = Array.from({ length: 105 }, (_, i) =>
    makeQuote({
      symbol: `T${String(i).padStart(3, "0")}`,
      market_cap: (i + 1) * 1_000_000_000_000,
      total_value: (200 - i) * 1_000_000_000,
      is_vn30: i % 10 === 0,
      sector: i % 2 === 0 ? "Banks" : "  ",
    }),
  );
  many.push(
    makeQuote({ symbol: "ZERO", market_cap: 0 }),
    makeQuote({ symbol: "NEG", market_cap: -5 }),
    makeQuote({ symbol: "NULLCAP", market_cap: null }),
    makeQuote({ symbol: "TIE_B", market_cap: 105_000_000_000_000 }),
    makeQuote({ symbol: "TIE_A", market_cap: 105_000_000_000_000 }),
  );

  const top100 = selectIntradayHeatmapItems(many, "top100");
  assert.equal(top100.length, 100);
  // Highest cap tie (105T) breaks ascending by symbol: T104 < TIE_A < TIE_B
  assert.deepEqual(
    top100.slice(0, 3).map((item) => item.ticker),
    ["T104", "TIE_A", "TIE_B"],
  );
  assert.ok(!top100.some((item) => ["ZERO", "NEG", "NULLCAP"].includes(item.ticker)));
  assert.equal(top100[0].sector, "Banks");
  assert.equal(top100[0].market_cap, 105_000_000_000_000);
  // Whitespace-only sector normalizes to "Other"
  const oddSector = top100.find((item) => item.ticker === "T103");
  assert.equal(oddSector?.sector, "Other");

  // 2. vn30 filters strictly to is_vn30 === true and falls back missing/zero cap to 1.0
  const vn30Items = [
    makeQuote({ symbol: "NON", is_vn30: false, market_cap: 999 }),
    makeQuote({ symbol: "VCB", is_vn30: true, market_cap: 500 }),
    makeQuote({ symbol: "MISS", is_vn30: true, market_cap: null }),
    makeQuote({ symbol: "ZERO", is_vn30: true, market_cap: 0 }),
  ];
  const vn30 = selectIntradayHeatmapItems(vn30Items, "vn30");
  assert.deepEqual(
    vn30.map((item) => [item.ticker, item.market_cap]),
    [
      ["VCB", 500],
      ["MISS", 1.0],
      ["ZERO", 1.0],
    ],
  );

  // 3. sizeBy = "total_value" keeps top100 selection while mapping market_cap to clamped total_value
  const byValue = selectIntradayHeatmapItems(
    [
      makeQuote({ symbol: "AAA", market_cap: 200, total_value: -10 }),
      makeQuote({ symbol: "BBB", market_cap: 100, total_value: 5000 }),
      makeQuote({ symbol: "NOCAP", market_cap: null, total_value: 99999 }),
    ],
    "top100",
    "total_value",
  );
  assert.deepEqual(
    byValue.map((item) => [item.ticker, item.market_cap, item.value]),
    [
      ["AAA", 0, -10],
      ["BBB", 5000, 5000],
    ],
  );
});
