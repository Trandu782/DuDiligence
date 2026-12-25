"""FastAPI routes for Strategy Lab (/api/v1/strategy-lab)."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from datetime import date
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import ValidationError

from app.api.v1.data import get_data_service
from app.api.v1.strategy_lab.schemas import (
    CashFlowEventResponse,
    StrategyLabAssumptions,
    StrategyLabComponentOption,
    StrategyLabDefaults,
    StrategyLabMetricsResponse,
    StrategyLabOptionsResponse,
    StrategyLabRunRequest,
    StrategyLabRunResponse,
    StrategyLabSeriesResponse,
    WeightSnapshotResponse,
)
from core.market_rules import DEFAULT_MARKET_RULES
from core.optimize import DEFAULT_MAX_WEIGHT
from core.settings import Settings, UserSettings
from core.strategy_lab import (
    DEFAULT_LOT_SIZE,
    MAX_STRATEGIES,
    FundamentalSnapshot,
    StrategyLabError,
    StrategyLabMetrics,
    StrategySeries,
    StrategySpec,
    allocation_requires_fundamentals,
    allocation_strategies,
    funding_schedules,
    run_strategy_lab,
)
from core.universe import normalize_exchange
from core.validation import format_validation_error
from data.benchmarks import BENCHMARK_BY_CODE, BENCHMARKS
from data.context import get_context
from data.models import PriceSeries, SymbolInfo
from data.service import DataService
from data.v2.fundamentals import load_point_in_time_ratios
from data.v2.store import V2Store

router = APIRouter(tags=["strategy-lab"])

_OPTIONS_CACHE_CONTROL = (
    "public, max-age=3600, s-maxage=43200, stale-while-revalidate=86400"
)
_MAX_BENCHMARK_CACHE_ENTRIES = 64
_benchmark_cache_lock = threading.Lock()
_benchmark_cache: OrderedDict[
    tuple[str, str | None, str, date, date, date | None], PriceSeries
] = OrderedDict()


def clear_strategy_lab_benchmark_cache() -> None:
    """Clear the process-wide Strategy Lab benchmark cache (used by tests)."""
    with _benchmark_cache_lock:
        _benchmark_cache.clear()


def _dedupe(symbols: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for sym in symbols:
        code = sym.strip().upper()
        if code and code not in seen:
            seen.add(code)
            ordered.append(code)
    return ordered


def _validate_known_symbols_and_as_of(
    service: DataService,
    codes: list[str],
) -> tuple[dict[str, SymbolInfo], date | None]:
    symbols_by_code = service.get_symbols_batch(codes)
    missing = [code for code in codes if code not in symbols_by_code]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Unknown ticker symbol(s): {', '.join(missing)}. "
                "Pick valid HOSE, HNX, or UPCoM stocks from the universe."
            ),
        )
    with get_context().session_factory() as session:
        data_as_of = V2Store(session).overall_latest_price_date()
    return symbols_by_code, data_as_of


def _get_cached_benchmark(
    service: DataService,
    benchmark: str,
    start: date,
    end: date,
    data_as_of: date | None,
) -> PriceSeries:
    ctx = get_context()
    key = (ctx.backend_id, ctx.snapshot_version, benchmark, start, end, data_as_of)
    with _benchmark_cache_lock:
        cached = _benchmark_cache.get(key)
        if cached is not None:
            _benchmark_cache.move_to_end(key)
            return cached

    series = service.get_index_prices(benchmark, start=start, end=end)
    with _benchmark_cache_lock:
        _benchmark_cache[key] = series
        _benchmark_cache.move_to_end(key)
        while len(_benchmark_cache) > _MAX_BENCHMARK_CACHE_ENTRIES:
            _benchmark_cache.popitem(last=False)
    return series


def _load_aligned_prices(
    service: DataService,
    codes: list[str],
    start: date,
    end: date,
) -> tuple[list[date], np.ndarray]:
    """Load daily adj_close prices via DataService.get_prices_v2_batch and align on union dates."""
    batch = service.get_prices_v2_batch(codes, start=start, end=end, include_volume=False)
    date_set: set[date] = set()
    price_maps: list[dict[date, float]] = []
    for code in codes:
        series = batch.get(code)
        rows = series.rows if series is not None else ()
        mapping: dict[date, float] = {}
        for row in rows:
            if start <= row.date <= end and row.adj_close > 0.0:
                mapping[row.date] = float(row.adj_close)
                date_set.add(row.date)
        price_maps.append(mapping)

    dates = sorted(date_set)
    if len(dates) < 2:
        raise HTTPException(
            status_code=422,
            detail="Insufficient historical price data for the requested symbols and window.",
        )

    matrix = np.full((len(dates), len(codes)), np.nan, dtype=np.float64)
    date_index = {d: idx for idx, d in enumerate(dates)}
    for j, mapping in enumerate(price_maps):
        for d, px in mapping.items():
            matrix[date_index[d], j] = px
    return dates, matrix


def _align_benchmark_prices(
    dates: list[date],
    index_series: PriceSeries,
) -> np.ndarray | None:
    if not index_series.rows:
        return None
    by_date = {
        row.date: float(row.adj_close)
        for row in index_series.rows
        if row.adj_close > 0.0
    }
    if not by_date:
        return None
    arr = np.full(len(dates), np.nan, dtype=np.float64)
    last_px = np.nan
    for idx, d in enumerate(dates):
        if d in by_date:
            last_px = by_date[d]
        arr[idx] = last_px
    if not np.isfinite(arr).any():
        return None
    return arr


def _load_point_in_time_fundamentals(
    codes: list[str],
    end: date,
) -> dict[str, tuple[FundamentalSnapshot, ...]]:
    """Load strictly lagged point-in-time ratios via the active backend."""
    rows_by_symbol = load_point_in_time_ratios(
        get_context().session_factory,
        codes,
        as_of_end=end,
    )
    return {
        sym: tuple(
            FundamentalSnapshot(
                symbol=row.symbol,
                period_end=row.period_end,
                period_type=row.period_type,
                roe=row.roe,
                pe=row.pe,
                pb=row.pb,
                debt_to_equity=row.debt_to_equity,
                available_date=row.available_date,
            )
            for row in rows
        )
        for sym, rows in rows_by_symbol.items()
    }


def _map_metrics(m: StrategyLabMetrics) -> StrategyLabMetricsResponse:
    return StrategyLabMetricsResponse(
        total_budget_vnd=m.total_budget_vnd,
        total_invested_vnd=m.total_invested_vnd,
        ending_reserve_cash_vnd=m.ending_reserve_cash_vnd,
        final_value_vnd=m.final_value_vnd,
        net_profit_vnd=m.net_profit_vnd,
        net_profit_pct=m.net_profit_pct,
        xirr=m.xirr,
        twr=m.twr,
        annualized_volatility=m.annualized_volatility,
        sharpe=m.sharpe,
        max_drawdown=m.max_drawdown,
        annual_turnover=m.annual_turnover,
        total_fees_and_tax_vnd=m.total_fees_and_tax_vnd,
        cost_drag_pct=m.cost_drag_pct,
        total_fees_vnd=m.total_fees_vnd,
        total_tax_vnd=m.total_tax_vnd,
        ending_residual_cash_vnd=m.ending_residual_cash_vnd,
    )


def _map_series(s: StrategySeries) -> StrategyLabSeriesResponse:
    return StrategyLabSeriesResponse(
        id=s.id,
        label=s.label,
        dates=[d.isoformat() for d in s.dates],
        total_value_vnd=list(s.total_value_vnd),
        invested_equity_vnd=list(s.invested_equity_vnd),
        cash_vnd=list(s.cash_vnd),
        cumulative_contributed_vnd=list(s.cumulative_contributed_vnd),
        twr_growth_100=list(s.twr_growth_100),
        drawdown=list(s.drawdown),
        residual_cash_vnd=list(s.residual_cash_vnd),
        reserve_cash_vnd=list(s.reserve_cash_vnd),
        metrics=_map_metrics(s.metrics),
        cash_flows=[
            CashFlowEventResponse(
                date=cf.date.isoformat(),
                amount_vnd=cf.amount_vnd,
                kind=cf.kind,
                note=cf.note,
            )
            for cf in s.cash_flows
        ],
        weight_snapshots=[
            WeightSnapshotResponse(date=snap.date.isoformat(), weights=dict(snap.weights))
            for snap in s.weight_snapshots
        ],
        average_weights=dict(s.average_weights),
        trade_count=s.trade_count,
        sell_count=s.sell_count,
        rebalance_sell_days=s.rebalance_sell_days,
        scheduled_rebalance_days=s.scheduled_rebalance_days,
        warnings=list(s.warnings),
    )


@router.get("/strategy-lab/options", response_model=StrategyLabOptionsResponse)
def get_strategy_lab_options(response: Response) -> StrategyLabOptionsResponse:
    """Return registered funding schedules, allocations, overlays, and limits."""
    response.headers["Cache-Control"] = _OPTIONS_CACHE_CONTROL
    settings = Settings()
    return StrategyLabOptionsResponse(
        funding_schedules=[
            StrategyLabComponentOption(
                id=info.id,
                name=info.name,
                description=info.description,
                parameter_schema=info.parameter_schema,
            )
            for info in funding_schedules.describe()
        ],
        allocation_strategies=[
            StrategyLabComponentOption(
                id=info.id,
                name=info.name,
                description=info.description,
                parameter_schema=info.parameter_schema,
            )
            for info in allocation_strategies.describe()
        ],
        trend_filter_scopes=["benchmark", "per_stock"],
        rebalance_triggers=["none", "calendar", "threshold_band"],
        benchmarks=[
            *(b.code for b in BENCHMARKS if b.discontinued_after is None),
            *(b.code for b in BENCHMARKS if b.discontinued_after is not None),
        ],
        lot_modes=["fractional", "board_lot_100"],
        cash_yield_modes=["zero", "risk_free"],
        max_stocks=settings.max_optimize_stocks,
        max_strategies=MAX_STRATEGIES,
        defaults=StrategyLabDefaults(
            total_budget_vnd=100_000_000.0,
            lot_mode="board_lot_100",
            cash_yield_mode="zero",
            max_weight=DEFAULT_MAX_WEIGHT,
            benchmark="VNINDEX",
        ),
    )


@router.post("/strategy-lab/run", response_model=StrategyLabRunResponse)
def run_strategy_lab_endpoint(
    request: StrategyLabRunRequest,
    service: Annotated[DataService, Depends(get_data_service)],
) -> StrategyLabRunResponse:
    """Simulate 1 to 6 composable strategies with VND cash-flow accounting."""
    t0 = time.perf_counter()
    if request.start > request.end:
        raise HTTPException(status_code=422, detail="start must not be after end.")

    codes = _dedupe(request.symbols)
    if not codes:
        raise HTTPException(status_code=422, detail="Provide at least one symbol.")

    app_settings = Settings()
    if len(codes) > app_settings.max_optimize_stocks:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Too many symbols ({len(codes)}); maximum allowed is "
                f"{app_settings.max_optimize_stocks}."
            ),
        )

    benchmark = request.benchmark.strip().upper()
    if benchmark not in BENCHMARK_BY_CODE:
        raise HTTPException(status_code=422, detail=f"Unknown benchmark {benchmark!r}.")

    symbols_by_code, data_as_of = _validate_known_symbols_and_as_of(service, codes)
    dates, price_matrix = _load_aligned_prices(service, codes, request.start, request.end)

    index_series = _get_cached_benchmark(
        service, benchmark, request.start, request.end, data_as_of
    )
    benchmark_prices = _align_benchmark_prices(dates, index_series)

    exchanges = {
        code: normalize_exchange(symbols_by_code[code].exchange)
        if symbols_by_code[code].exchange
        else "HOSE"
        for code in codes
    }
    user_settings = request.settings or UserSettings()
    specs = [
        StrategySpec(
            id=s.id,
            label=s.label,
            funding=s.funding,
            allocation=s.allocation,
            trend_filter=s.trend_filter,
            rebalance_trigger=s.rebalance_trigger,
        )
        for s in request.strategies
    ]

    needs_fundamentals = any(
        allocation_requires_fundamentals(spec.allocation.id) for spec in specs
    )
    fundamental_snapshots = (
        _load_point_in_time_fundamentals(codes, request.end)
        if needs_fundamentals
        else None
    )

    try:
        result = run_strategy_lab(
            dates=dates,
            symbols=codes,
            prices=price_matrix,
            strategies=specs,
            total_budget_vnd=request.total_budget_vnd,
            user_settings=user_settings,
            lot_mode=request.lot_mode,
            cash_yield_mode=request.cash_yield_mode,
            benchmark_prices=benchmark_prices,
            benchmark_label=benchmark,
            sectors=request.sectors,
            exchanges=exchanges,
            fundamental_snapshots=fundamental_snapshots,
        )
    except (StrategyLabError, ValidationError) as exc:
        detail = (
            format_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        )
        raise HTTPException(status_code=422, detail=detail) from None

    baselines = [
        _map_series(b)
        for b in (result.benchmark, result.benchmark_dca)
        if b is not None
    ]
    compute_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    return StrategyLabRunResponse(
        dates=[d.isoformat() for d in result.dates],
        strategies=[_map_series(s) for s in result.strategies],
        baselines=baselines,
        warnings=list(result.warnings),
        assumptions=StrategyLabAssumptions(
            brokerage_fee_rate=float(user_settings.brokerage_fee_rate),
            risk_free_rate=user_settings.risk_free_rate,
            sell_tax=float(DEFAULT_MARKET_RULES.sell_tax),
            lot_size=DEFAULT_LOT_SIZE,
            data_as_of=data_as_of.isoformat() if data_as_of is not None else None,
        ),
        lot_mode=result.lot_mode,
        cash_yield_mode=result.cash_yield_mode,
        compute_ms=compute_ms,
    )
