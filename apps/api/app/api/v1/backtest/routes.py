"""FastAPI routes for out-of-sample backtesting across HOSE and UPCoM stocks."""

from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import date
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import ValidationError

from app.api.v1.backtest.schemas import (
    BacktestDefaults,
    BacktestMethodOption,
    BacktestMetricsResponse,
    BacktestOptionsResponse,
    BacktestRequest,
    BacktestResponse,
    BacktestSeriesResponse,
    BootstrapBandSeriesResponse,
    BootstrapResponse,
    BootstrapStatSummaryResponse,
    PrecomputedReturnsPayload,
    WeightSnapshotResponse,
)
from app.api.v1.data import get_data_service
from app.api.v1.schemas import assumptions_from
from core.backtest import (
    BacktestError,
    BacktestMetrics,
    BacktestSeries,
    backtest_methods,
    run_block_bootstrap,
)
from core.optimize import DEFAULT_MAX_WEIGHT, ConstraintSpec
from core.risk import aligned_benchmark_returns
from core.settings import Settings, UserSettings
from core.universe import DailyBar, SymbolSeries, build_universe, normalize_exchange
from core.validation import format_validation_error
from data.benchmarks import BENCHMARK_BY_CODE
from data.context import get_context
from data.models import PriceSeries, SymbolInfo
from data.service import DataService
from data.v2.store import V2Store

router = APIRouter(tags=["backtest"])

_SUSPENDED_TYPES = frozenset({"suspended", "halted"})
_DELISTED_TYPES = frozenset({"delisted", "delisting", "removed"})

_OPTIONS_CACHE_CONTROL = "public, max-age=3600, s-maxage=43200, stale-while-revalidate=86400"
_MAX_BENCHMARK_CACHE_ENTRIES = 64
_benchmark_cache_lock = threading.Lock()
_benchmark_cache: OrderedDict[
    tuple[str, str | None, str, date, date, date | None], PriceSeries
] = OrderedDict()


def clear_backtest_benchmark_cache() -> None:
    """Clear the process-wide benchmark series cache (used by tests)."""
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
                "Pick valid HOSE or UPCoM stocks from the universe."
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


def _extract_precomputed_returns(
    payload: PrecomputedReturnsPayload,
    codes: list[str],
    start: date,
    end: date,
) -> tuple[list[date], np.ndarray]:
    col_index = {col.strip().upper(): idx for idx, col in enumerate(payload.columns)}
    missing = [code for code in codes if code not in col_index]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"precomputed_returns is missing requested symbol(s): {', '.join(missing)}.",
        )
    col_indices = [col_index[code] for code in codes]
    filtered_dates: list[date] = []
    filtered_rows: list[list[float]] = []
    for d, row in zip(payload.dates, payload.data, strict=True):
        if start <= d <= end:
            filtered_dates.append(d)
            filtered_rows.append(
                [np.nan if row[i] is None else float(row[i]) for i in col_indices]  # type: ignore[arg-type]
            )
    if len(filtered_dates) < 2:
        raise HTTPException(
            status_code=422,
            detail="precomputed_returns has fewer than 2 rows in the [start, end] range.",
        )
    return filtered_dates, np.asarray(filtered_rows, dtype=np.float64)


def _load_returns_from_db(
    service: DataService,
    codes: list[str],
    symbols_by_code: dict[str, SymbolInfo],
    start: date,
    end: date,
) -> tuple[list[date], np.ndarray]:
    batch = service.get_prices_v2_batch(codes, start=start, end=end, include_volume=False)
    series_list = []
    for code in codes:
        price_series = batch.get(code)
        rows = price_series.rows if price_series is not None else ()
        info = symbols_by_code.get(code)
        exchange = normalize_exchange(info.exchange) if info and info.exchange else "HOSE"
        security_type = (info.type or "").strip().lower() if info is not None else ""
        series_list.append(
            SymbolSeries(
                code=code,
                exchange=exchange,
                suspended=security_type in _SUSPENDED_TYPES,
                delisted=security_type in _DELISTED_TYPES,
                bars=tuple(
                    DailyBar(
                        date=row.date,
                        close=row.close,
                        adj_close=row.adj_close,
                        volume=row.volume,
                    )
                    for row in rows
                ),
            )
        )
    universe = build_universe(series_list, [], start, end)
    if len(universe.returns_dates) < 2 or not universe.symbols:
        raise HTTPException(
            status_code=422,
            detail="Insufficient historical price data for the requested symbols and window.",
        )
    # Realign matrix columns to requested `codes` order
    uni_idx = {sym: idx for idx, sym in enumerate(universe.symbols)}
    matrix = np.full((len(universe.returns_dates), len(codes)), np.nan, dtype=np.float64)
    for j, code in enumerate(codes):
        if code in uni_idx:
            matrix[:, j] = universe.returns_matrix[:, uni_idx[code]]
    return list(universe.returns_dates), matrix


def _map_metrics(m: BacktestMetrics) -> BacktestMetricsResponse:
    return BacktestMetricsResponse(
        cagr=m.cagr,
        annualized_volatility=m.annualized_volatility,
        sharpe=m.sharpe,
        max_drawdown=m.max_drawdown,
        annual_turnover=m.annual_turnover,
        total_cost_drag=m.total_cost_drag,
        in_sample_sharpe=m.in_sample_sharpe,
        in_sample_cagr=m.in_sample_cagr,
    )


def _map_series(s: BacktestSeries) -> BacktestSeriesResponse:
    return BacktestSeriesResponse(
        id=s.id,
        label=s.label,
        dates=[d.isoformat() for d in s.dates],
        gross_growth=list(s.gross_growth),
        net_growth=list(s.net_growth),
        gross_drawdown=list(s.gross_drawdown),
        net_drawdown=list(s.net_drawdown),
        gross_metrics=_map_metrics(s.gross_metrics),
        net_metrics=_map_metrics(s.net_metrics),
        weight_snapshots=[
            WeightSnapshotResponse(date=snap.date.isoformat(), weights=dict(snap.weights))
            for snap in s.weight_snapshots
        ],
        average_weights=dict(s.average_weights),
    )


@router.get("/backtest/options", response_model=BacktestOptionsResponse)
def get_backtest_options(response: Response) -> BacktestOptionsResponse:
    """Out-of-sample backtesting across HOSE and UPCoM stocks (up to max_stocks)."""
    response.headers["Cache-Control"] = _OPTIONS_CACHE_CONTROL
    settings = Settings()
    methods = [
        BacktestMethodOption(
            id=info.id,
            name=info.name,
            description=info.description,
            parameter_schema=info.parameter_schema,
        )
        for info in backtest_methods.describe()
    ]
    return BacktestOptionsResponse(
        methods=methods,
        defaults=BacktestDefaults(
            method_id="chronological_split",
            train_ratio=0.70,
            window_type="rolling",
            lookback_days=252,
            rebalance_days=63,
            num_paths=1000,
            expected_block_length=20,
            horizon_days=252,
            benchmark="VNINDEX",
            max_weight=DEFAULT_MAX_WEIGHT,
        ),
        beta_universe="all",
        max_stocks=settings.max_optimize_stocks,
    )


@router.post("/backtest", response_model=BacktestResponse | BootstrapResponse)
def run_backtest_endpoint(
    request: BacktestRequest,
    service: Annotated[DataService, Depends(get_data_service)],
) -> BacktestResponse | BootstrapResponse:
    """Out-of-sample backtesting across HOSE and UPCoM stocks (up to max_stocks)."""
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

    symbols_by_code, data_as_of = _validate_known_symbols_and_as_of(service, codes)

    user_settings = request.settings or UserSettings()

    if request.precomputed_returns is not None:
        dates, returns_matrix = _extract_precomputed_returns(
            request.precomputed_returns, codes, request.start, request.end
        )
        used_precomputed = True
    else:
        dates, returns_matrix = _load_returns_from_db(
            service, codes, symbols_by_code, request.start, request.end
        )
        used_precomputed = False

    if request.method_id == "block_bootstrap":
        if not request.target_weights:
            raise HTTPException(
                status_code=422,
                detail="target_weights is required for block_bootstrap.",
            )
        if any(w < 0.0 for w in request.target_weights.values()):
            raise HTTPException(
                status_code=422,
                detail="target_weights must not contain negative weights.",
            )
        if sum(w for w in request.target_weights.values() if w > 0.0) <= 0.0:
            raise HTTPException(
                status_code=422,
                detail="target_weights must have at least one positive weight.",
            )
        try:
            boot = run_block_bootstrap(
                dates=dates,
                symbols=codes,
                returns=returns_matrix,
                target_weights=request.target_weights,
                risk_free_rate=user_settings.risk_free_rate,
                params=request.params,
            )
        except (BacktestError, ValidationError) as exc:
            detail = (
                format_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
            )
            raise HTTPException(status_code=422, detail=detail) from None

        return BootstrapResponse(
            method_id=boot.method_id,
            method_name=boot.method_name,
            num_paths=boot.num_paths,
            expected_block_length=boot.expected_block_length,
            horizon_days=boot.horizon_days,
            seed=boot.seed,
            growth_bands=BootstrapBandSeriesResponse(
                days=list(boot.growth_bands.days),
                p5=list(boot.growth_bands.p5),
                p25=list(boot.growth_bands.p25),
                p50=list(boot.growth_bands.p50),
                p75=list(boot.growth_bands.p75),
                p95=list(boot.growth_bands.p95),
                equal_weight_p50=list(boot.growth_bands.equal_weight_p50),
            ),
            sharpe=BootstrapStatSummaryResponse(
                p5=boot.sharpe.p5, p50=boot.sharpe.p50, p95=boot.sharpe.p95
            ),
            cagr=BootstrapStatSummaryResponse(
                p5=boot.cagr.p5, p50=boot.cagr.p50, p95=boot.cagr.p95
            ),
            volatility=BootstrapStatSummaryResponse(
                p5=boot.volatility.p5, p50=boot.volatility.p50, p95=boot.volatility.p95
            ),
            max_drawdown=BootstrapStatSummaryResponse(
                p5=boot.max_drawdown.p5,
                p50=boot.max_drawdown.p50,
                p95=boot.max_drawdown.p95,
            ),
            win_rate_vs_equal_weight=boot.win_rate_vs_equal_weight,
            warnings=list(boot.warnings),
            assumptions=assumptions_from(user_settings),
            used_precomputed_returns=used_precomputed,
            symbols=list(boot.symbols),
            target_weights=dict(boot.target_weights),
            equal_weights=dict(boot.equal_weights),
            portfolio_label=(request.portfolio_label or "").strip() or "Selected Mix (w*)",
        )

    benchmark = request.benchmark.strip().upper()
    if benchmark not in BENCHMARK_BY_CODE:
        raise HTTPException(status_code=422, detail=f"Unknown benchmark {benchmark!r}.")

    index_series = _get_cached_benchmark(
        service, benchmark, request.start, request.end, data_as_of
    )
    benchmark_returns = (
        aligned_benchmark_returns(
            dates,
            [row.date for row in index_series.rows],
            [row.adj_close for row in index_series.rows],
        )
        if index_series.rows
        else None
    )

    constraint_specs: list[ConstraintSpec] = [
        ConstraintSpec(id="max_weight", params={"max_weight": request.max_weight})
    ]
    if request.max_sector_weight is not None:
        constraint_specs.append(
            ConstraintSpec(
                id="max_sector_weight",
                params={"max_sector_weight": request.max_sector_weight},
            )
        )

    try:
        method = backtest_methods.get(request.method_id)()
        result = method.run(
            dates=dates,
            symbols=codes,
            returns=returns_matrix,
            constraint_specs=constraint_specs,
            user_settings=user_settings,
            sectors=request.sectors,
            benchmark_returns=benchmark_returns,
            benchmark_label=benchmark,
            params=request.params,
        )
    except (BacktestError, ValidationError, KeyError) as exc:
        detail = format_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        raise HTTPException(status_code=422, detail=detail) from None

    return BacktestResponse(
        method_id=result.method_id,
        method_name=result.method_name,
        oos_start=result.oos_start.isoformat(),
        oos_end=result.oos_end.isoformat(),
        dates=[d.isoformat() for d in result.dates],
        strategies=[_map_series(s) for s in result.strategies],
        baselines=[_map_series(b) for b in result.baselines],
        warnings=list(result.warnings),
        rebalance_dates=[d.isoformat() for d in result.rebalance_dates],
        assumptions=assumptions_from(user_settings),
        used_precomputed_returns=used_precomputed,
    )
