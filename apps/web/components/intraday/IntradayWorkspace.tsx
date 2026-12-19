"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { selectClass } from "@/components/ui/Field";
import { AlertTriangleIcon } from "@/components/ui/Icons";
import {
  detectIndexFlashes,
  detectQuoteFlashes,
  fetchIntradayBoard,
  fetchIntradayStatus,
  formatIctTime,
  formatProviderLabel,
  formatSessionPhase,
  isActiveSessionPhase,
  isIntradayBetaEnabled,
  shouldAutoPoll,
  triggerIntradayRefresh,
  type BoardSortField,
  type IntradayBoardResponse,
  type IntradayStatusResponse,
  type QuoteFlashDirection,
  type SortDirection,
} from "@/lib/intraday";

import { IntradayBoardTable } from "./IntradayBoardTable";
import { IntradayIndicesStrip } from "./IntradayIndicesStrip";
import { IntradayMarketHeatmap } from "./IntradayMarketHeatmap";
import { IntradaySectorStrip } from "./IntradaySectorStrip";
import { IntradaySummaryCards } from "./IntradaySummaryCards";
import { IntradayTickerDrawer } from "./IntradayTickerDrawer";

type PollIntervalOption = 5 | 15 | "paused";

export function IntradayWorkspace() {
  const frontendEnabled = isIntradayBetaEnabled();

  const [status, setStatus] = useState<IntradayStatusResponse | null>(null);
  const [board, setBoard] = useState<IntradayBoardResponse | null>(null);
  const [loading, setLoading] = useState(frontendEnabled);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [cooldownMessage, setCooldownMessage] = useState<string | null>(null);

  const [pollOption, setPollOption] = useState<PollIntervalOption>(5);
  const [isDocumentHidden, setIsDocumentHidden] = useState<boolean>(
    () => typeof document !== "undefined" && document.visibilityState === "hidden",
  );

  // Board filter/sort & drawer state
  const [selectedSector, setSelectedSector] = useState<string | null>(null);
  const [exchange, setExchange] = useState("ALL");
  const [sortBy, setSortBy] = useState<BoardSortField>("total_value");
  const [sortDir, setSortDir] = useState<SortDirection>("desc");
  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(null);

  const [flashes, setFlashes] = useState<Record<string, QuoteFlashDirection>>({});
  const [indexFlashes, setIndexFlashes] = useState<Record<string, QuoteFlashDirection>>({});
  const prevPricesRef = useRef<Map<string, number>>(new Map());
  const prevIndexValuesRef = useRef<Map<string, number>>(new Map());
  const flashTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const applyBoardPayload = useCallback((nextBoard: IntradayBoardResponse) => {
    const nextFlashes = detectQuoteFlashes(prevPricesRef.current, nextBoard.items);
    const updatedPriceMap = new Map<string, number>();
    for (const q of nextBoard.items) {
      updatedPriceMap.set(q.symbol, q.effective_price);
    }
    prevPricesRef.current = updatedPriceMap;

    const nextIndices = nextBoard.indices ?? [];
    const nextIndexFlashes = detectIndexFlashes(prevIndexValuesRef.current, nextIndices);
    const updatedIndexMap = new Map<string, number>();
    for (const idx of nextIndices) {
      updatedIndexMap.set(idx.code, idx.value);
    }
    prevIndexValuesRef.current = updatedIndexMap;

    setBoard(nextBoard);
    setStatus((prev) => ({
      enabled: true,
      session_phase: nextBoard.session_phase,
      provider_used: nextBoard.provider_used,
      as_of: nextBoard.as_of,
      stale_seconds: nextBoard.stale_seconds,
      ticker_count: nextBoard.total_count,
      is_provisional: nextBoard.is_provisional,
      error_count: prev?.error_count ?? 0,
    }));

    const hasQuoteFlashes = Object.keys(nextFlashes).length > 0;
    const hasIndexFlashes = Object.keys(nextIndexFlashes).length > 0;
    if (hasQuoteFlashes || hasIndexFlashes) {
      if (hasQuoteFlashes) setFlashes(nextFlashes);
      if (hasIndexFlashes) setIndexFlashes(nextIndexFlashes);
      if (flashTimerRef.current) clearTimeout(flashTimerRef.current);
      flashTimerRef.current = setTimeout(() => {
        setFlashes({});
        setIndexFlashes({});
      }, 900);
    }
  }, []);

  const loadInitialOrPoll = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const nextStatus = await fetchIntradayStatus(signal);
        setStatus(nextStatus);
        if (!nextStatus.enabled) {
          setError(null);
          return;
        }
        const nextBoard = await fetchIntradayBoard({}, signal);
        applyBoardPayload(nextBoard);
        setError(null);
      } catch (err: unknown) {
        if (signal?.aborted) return;
        setError(err instanceof Error ? err.message : "Failed to load intraday board");
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [applyBoardPayload],
  );

  // Initial load on mount
  useEffect(() => {
    if (!frontendEnabled) return;
    const controller = new AbortController();
    void loadInitialOrPoll(controller.signal);
    return () => {
      controller.abort();
      if (flashTimerRef.current) clearTimeout(flashTimerRef.current);
    };
  }, [frontendEnabled, loadInitialOrPoll]);

  // Track document visibility to pause background polling when tab is hidden
  useEffect(() => {
    if (typeof document === "undefined") return;
    function handleVisibility() {
      const hidden = document.visibilityState === "hidden";
      setIsDocumentHidden(hidden);
    }
    document.addEventListener("visibilitychange", handleVisibility);
    return () => document.removeEventListener("visibilitychange", handleVisibility);
  }, []);

  const currentPhase = board?.session_phase ?? status?.session_phase ?? "CLOSED";
  const pollIntervalSeconds = pollOption === "paused" ? null : pollOption;
  const backendEnabled = status?.enabled ?? true;
  const autoPollActive =
    frontendEnabled &&
    backendEnabled &&
    shouldAutoPoll({
      pollIntervalSeconds,
      sessionPhase: currentPhase,
      isDocumentHidden,
    });

  // Auto-poll effect during active sessions when tab is visible
  useEffect(() => {
    if (!autoPollActive || pollIntervalSeconds === null) return;
    let cancelled = false;
    let pollController: AbortController | null = null;
    const id = setInterval(() => {
      if (cancelled) return;
      pollController?.abort();
      pollController = new AbortController();
      const { signal } = pollController;
      void fetchIntradayBoard({}, signal)
        .then((nextBoard) => {
          if (!cancelled && !signal.aborted) {
            applyBoardPayload(nextBoard);
            setError(null);
          }
        })
        .catch((err: unknown) => {
          if (cancelled || signal.aborted) return;
          if (err instanceof Error && err.name === "AbortError") return;
          setError(err instanceof Error ? err.message : "Intraday poll failed");
        });
    }, pollIntervalSeconds * 1000);

    return () => {
      cancelled = true;
      pollController?.abort();
      clearInterval(id);
    };
  }, [autoPollActive, pollIntervalSeconds, applyBoardPayload]);

  const handleManualRefresh = useCallback(async () => {
    setRefreshing(true);
    setCooldownMessage(null);
    try {
      const res = await triggerIntradayRefresh();
      setStatus(res.status);
      if (!res.refreshed && res.cooldown_remaining_seconds > 0) {
        setCooldownMessage(
          `Refresh cooldown active (${res.cooldown_remaining_seconds.toFixed(1)}s remaining)`,
        );
      } else {
        const nextBoard = await fetchIntradayBoard({});
        applyBoardPayload(nextBoard);
      }
      setError(null);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Manual refresh failed");
    } finally {
      setRefreshing(false);
    }
  }, [applyBoardPayload]);

  const handleSortChange = useCallback(
    (field: BoardSortField) => {
      if (sortBy === field) {
        setSortDir((prev) => (prev === "desc" ? "asc" : "desc"));
      } else {
        setSortBy(field);
        setSortDir(field === "symbol" ? "asc" : "desc");
      }
    },
    [sortBy],
  );

  const handleCloseDrawer = useCallback(() => {
    setSelectedSymbol(null);
  }, []);

  const selectedQuote = useMemo(() => {
    if (!selectedSymbol || !board) return null;
    return board.items.find((item) => item.symbol === selectedSymbol) ?? null;
  }, [board, selectedSymbol]);

  if (!frontendEnabled) {
    return (
      <Card className="space-y-2">
        <div className="flex items-center gap-2">
          <h2 className="text-lg font-medium text-fg">Intraday Engine Disabled</h2>
        </div>
        <p className="text-sm text-fg-secondary">
          The intraday live board is disabled in this frontend build (
          <code className="font-mono text-xs">NEXT_PUBLIC_INTRADAY_BETA_ENABLED=false</code>).
          Official EOD analytics, portfolio optimization, and backtests are unaffected.
        </p>
      </Card>
    );
  }

  if (status && !status.enabled) {
    return (
      <div className="space-y-4">
        <Card className="border-accent/25 bg-accent-subtle/40 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-medium text-fg">Intraday Live Board</h2>
          </div>
          <p className="text-sm text-fg-secondary">
            The backend intraday engine is currently disabled (
            <code className="font-mono text-xs">INTRADAY_BETA_ENABLED=false</code>). Start the API
            with <code className="font-mono text-xs">INTRADAY_BETA_ENABLED=true</code> to stream the
            live market board. Official EOD pipelines remain isolated and active.
          </p>
        </Card>
      </div>
    );
  }

  const pauseReason =
    pollOption === "paused"
      ? "Paused by user"
      : isDocumentHidden
        ? "Auto-paused (tab hidden)"
        : !isActiveSessionPhase(currentPhase)
          ? `Auto-paused (${formatSessionPhase(currentPhase)})`
          : `Live · ${pollOption}s`;

  const effectiveAsOf = board?.as_of ?? status?.as_of ?? null;
  const effectiveProvider = board?.provider_used ?? status?.provider_used ?? null;
  const isProvisional = board?.is_provisional ?? status?.is_provisional ?? false;

  return (
    <div className="space-y-6">
      {/* Header & Freshness */}
      <Card className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-xl font-medium tracking-tight text-fg">
                Real-Time Intraday Board
              </h2>
              <Badge tone={isProvisional ? "warn" : "positive"}>
                {isProvisional ? "Provisional" : "Settled"}
              </Badge>
              <Badge tone={isActiveSessionPhase(currentPhase) ? "positive" : "neutral"}>
                {formatSessionPhase(currentPhase)}
              </Badge>
            </div>
            <p className="text-xs text-fg-secondary">
              Live Vietnam market feed — operates independently from official EOD analytics and backtests.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1.5">
              <label htmlFor="intraday-poll-select" className="text-xs text-fg-muted">
                Auto-Poll
              </label>
              <select
                id="intraday-poll-select"
                value={String(pollOption)}
                onChange={(e) => {
                  const val = e.target.value;
                  setPollOption(val === "paused" ? "paused" : (Number(val) as 5 | 15));
                }}
                className={`${selectClass} h-10 md:h-9 text-base md:text-xs`}
              >
                <option value="5">5s</option>
                <option value="15">15s</option>
                <option value="paused">Paused</option>
              </select>
            </div>

            <Button
              variant="secondary"
              size="sm"
              onClick={() => void handleManualRefresh()}
              disabled={refreshing || loading}
            >
              {refreshing ? "Refreshing..." : "Refresh"}
            </Button>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline pt-3 text-xs text-fg-secondary">
          <div className="flex flex-wrap items-center gap-3 font-mono tabular-nums">
            <span>
              Feed: <strong className="text-fg">{formatProviderLabel(effectiveProvider)}</strong>
            </span>
            <span>
              As of: <strong className="text-fg">{formatIctTime(effectiveAsOf)} ICT</strong>
            </span>
            <span>
              Tickers: <strong className="text-fg">{board?.total_count ?? status?.ticker_count ?? 0}</strong>
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {cooldownMessage && <span className="text-warn">{cooldownMessage}</span>}
            <Badge tone={autoPollActive ? "positive" : "neutral"}>{pauseReason}</Badge>
          </div>
        </div>
      </Card>

      {error && (
        <Card compact className="flex items-center gap-2 border-negative/30 bg-negative-subtle text-sm text-negative">
          <AlertTriangleIcon size={16} />
          <span>{error}</span>
        </Card>
      )}

      {loading && !board && (
        <Card className="py-12 text-center text-sm text-fg-muted">
          Loading live intraday board...
        </Card>
      )}

      {board && (
        <>
          <IntradayIndicesStrip
            indices={board.indices ?? []}
            flashes={indexFlashes}
          />
          <IntradaySummaryCards blocks={board.blocks} />
          <IntradaySectorStrip
            sectors={board.blocks.sector_summary}
            selectedSector={selectedSector}
            onSelectSector={setSelectedSector}
          />
          <IntradayMarketHeatmap
            items={board.items}
            asOf={effectiveAsOf}
            sessionPhase={currentPhase}
            isProvisional={isProvisional}
            flashes={flashes}
            selectedSector={selectedSector}
            onSelectSymbol={setSelectedSymbol}
          />
          <IntradayBoardTable
            items={board.items}
            sectors={board.blocks.sector_summary}
            selectedSector={selectedSector}
            onSectorChange={setSelectedSector}
            exchange={exchange}
            onExchangeChange={setExchange}
            sortBy={sortBy}
            sortDir={sortDir}
            onSortChange={handleSortChange}
            flashes={flashes}
            selectedSymbol={selectedSymbol}
            onSelectSymbol={setSelectedSymbol}
          />
        </>
      )}

      <IntradayTickerDrawer
        quote={selectedQuote}
        asOf={effectiveAsOf}
        onClose={handleCloseDrawer}
      />
    </div>
  );
}
