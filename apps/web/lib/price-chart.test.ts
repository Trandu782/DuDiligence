import assert from "node:assert/strict";
import { test } from "node:test";

import {
  computeEodDateRange,
  computeSma,
  formatIntradayChartTime,
  MA_LOOKBACK_CALENDAR_DAYS,
  mapDailyPriceBars,
  mapIntradayMinuteBars,
  resolveVisibleEodRange,
} from "./price-chart.ts";

test("computeEodDateRange adds 80-day lookback buffer and clamps month-end dates", () => {
  assert.equal(MA_LOOKBACK_CALENDAR_DAYS, 80);

  const threeM = computeEodDateRange("3m", "2026-12-23");
  assert.equal(threeM.end, "2026-12-23");
  assert.equal(threeM.visibleStart, "2026-09-23");
  assert.equal(threeM.fetchStart, "2026-07-05");

  // Month-end clamping: 2026-03-31 minus 1 month -> 2026-02-28 (non-leap year)
  const oneM = computeEodDateRange("1m", "2026-03-31");
  assert.equal(oneM.visibleStart, "2026-02-28");
  assert.equal(oneM.end, "2026-03-31");
  assert.equal(oneM.fetchStart, "2025-12-10");

  // Verify remaining timeframes compute clean ordered ISO dates
  for (const tf of ["6m", "1y", "3y", "5y"] as const) {
    const r = computeEodDateRange(tf, "2026-12-23");
    assert.ok(r.fetchStart < r.visibleStart);
    assert.ok(r.visibleStart < r.end);
  }
});

test("computeSma computes exact rolling averages and guards short series", () => {
  const bars = Array.from({ length: 12 }, (_, i) => ({
    time: `2026-01-${String(i + 1).padStart(2, "0")}`,
    close: i + 1,
  }));

  assert.deepEqual(computeSma(bars, 0), []);
  assert.deepEqual(computeSma(bars, 20), []);
  assert.deepEqual(computeSma(bars, 50), []);

  const sma10 = computeSma(bars, 10);
  assert.equal(sma10.length, 3);
  assert.deepEqual(sma10, [
    { time: "2026-01-10", value: 5.5 },
    { time: "2026-01-11", value: 6.5 },
    { time: "2026-01-12", value: 7.5 },
  ]);

  // Verify 50-period SMA on 55 bars yields 6 points
  const longBars = Array.from({ length: 55 }, (_, i) => ({
    time: i,
    close: 100,
  }));
  const sma50 = computeSma(longBars, 50);
  assert.equal(sma50.length, 6);
  assert.equal(sma50[0].value, 100);
});

test("mapDailyPriceBars deduplicates, sorts ascending, filters invalid rows, and colors volume", () => {
  const result = mapDailyPriceBars(
    [
      { date: "2026-01-03", open: 50, high: 52, low: 49, close: 49.5, volume: 1000 },
      { date: "2026-01-01", open: 48, high: 50, low: 47, close: 49, volume: 500 },
      // Duplicate date: later entry should win
      { date: "2026-01-01", open: 48, high: 51, low: 47.5, close: 50, volume: 700 },
      // Invalid rows should be skipped
      { date: "2026-01-02", open: 0, high: 50, low: 49, close: 50, volume: 100 },
      { date: "", open: 50, high: 51, low: 49, close: 50, volume: 100 },
    ],
    { up: "UP", down: "DOWN" },
  );

  assert.equal(result.candles.length, 2);
  assert.deepEqual(
    result.candles.map((c) => c.time),
    ["2026-01-01", "2026-01-03"],
  );
  assert.equal(result.candles[0].close, 50);
  assert.equal(result.candles[0].volume, 700);
  assert.deepEqual(result.volumes, [
    { time: "2026-01-01", value: 700, color: "UP" },
    { time: "2026-01-03", value: 1000, color: "DOWN" },
  ]);
});

test("mapIntradayMinuteBars converts ICT timestamps to epoch seconds and formats back in GMT+7", () => {
  const result = mapIntradayMinuteBars(
    [
      { minute_ts: "2026-11-25T09:16:00+07:00", open: 50100, high: 50200, low: 50000, close: 50000, volume: 200 },
      { minute_ts: "2026-11-25T09:15:00+07:00", open: 49900, high: 50100, low: 49900, close: 50100, volume: 100 },
      // Duplicate timestamp (UTC equivalent of 09:15+07:00) wins
      { minute_ts: "2026-11-25T02:15:00Z", open: 49900, high: 50150, low: 49900, close: 50150, volume: 150 },
      { minute_ts: "not-a-date", open: 50000, high: 50000, low: 50000, close: 50000, volume: 10 },
    ],
    { up: "UP", down: "DOWN" },
  );

  assert.equal(result.candles.length, 2);
  assert.equal(result.candles[0].close, 50150);
  assert.equal(result.candles[0].volume, 150);
  assert.equal(formatIntradayChartTime(result.candles[0].time), "09:15");
  assert.equal(formatIntradayChartTime(result.candles[1].time), "09:16");
  assert.equal(result.volumes[0].color, "UP");
  assert.equal(result.volumes[1].color, "DOWN");
});

test("resolveVisibleEodRange clamps to first bar on or after visibleStart", () => {
  const candles = [
    { time: "2026-07-10" },
    { time: "2026-09-25" },
    { time: "2026-10-10" },
    { time: "2026-12-23" },
  ];
  assert.deepEqual(resolveVisibleEodRange(candles, "2026-09-23"), {
    from: "2026-09-25",
    to: "2026-12-23",
  });
  assert.equal(resolveVisibleEodRange(candles, "2026-12-23"), null);
  assert.equal(resolveVisibleEodRange([{ time: "2026-12-23" }], "2026-09-23"), null);
});

test("mapDailyPriceBars prefers adj_close for pre-split bars, clamps high/low, and feeds SMA", () => {
  // 10-day series where the first bar is pre-split: raw close (200) is 2x adj_close (100)
  const rawBars = Array.from({ length: 10 }, (_, i) => ({
    date: `2026-01-${String(i + 1).padStart(2, "0")}`,
    open: 102,
    high: 103,
    low: 101,
    close: i === 0 ? 200 : 100,
    adj_close: 100,
    volume: 1000,
  }));

  const { candles, volumes } = mapDailyPriceBars(rawBars, { up: "UP", down: "DOWN" });

  // Pre-split candle uses adj_close (100), not raw close (200)
  assert.equal(candles[0].close, 100);
  assert.equal(candles[0].open, 102);
  // Clamped defensively: low <= min(open, low, close) and high >= max(open, high, close)
  assert.equal(candles[0].low, 100);
  assert.equal(candles[0].high, 103);
  // Down candle (100 < 102) instead of false giant green candle (200 >= 102)
  assert.equal(volumes[0].color, "DOWN");

  // MA10 reflects adj_close (all 100 -> SMA 100), not inflated by raw close 200 (-> 110)
  const sma10 = computeSma(candles, 10);
  assert.equal(sma10.length, 1);
  assert.equal(sma10[0].value, 100);
});
