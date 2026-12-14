"""FastAPI application factory and entrypoint for the Vercel Python function."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.backtest import router as backtest_router
from app.api.v1.data import router as data_router
from app.api.v1.health import router as health_router
from app.api.v1.intraday import (
    build_default_intraday_poller,
)
from app.api.v1.intraday import (
    router as intraday_router,
)
from app.api.v1.optimize import router as optimize_router
from app.api.v1.pnl import router as pnl_router
from app.api.v1.portfolio import router as portfolio_router
from app.api.v1.rebalance import router as rebalance_router
from app.api.v1.risk import router as risk_router
from app.api.v1.settings import router as settings_router
from app.api.v1.strategy_lab import router as strategy_lab_router
from app.api.v1.universe import router as universe_router
from app.api.v1.v2 import router as v2_router
from app.backend_middleware import DatabaseBackendMiddleware
from app.security import (
    BodySizeLimitMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
)
from core.settings import Settings
from data.v2.intraday.config import IntradaySettings

API_V1_PREFIX = "/api/v1"
logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Start the isolated BETA intraday poller only when ``INTRADAY_BETA_ENABLED=true``."""
    intraday_settings = IntradaySettings()
    if not intraday_settings.enabled:
        yield
        return

    poller = build_default_intraday_poller(intraday_settings)
    application.state.intraday_poller = poller
    poller.start()
    try:
        yield
    finally:
        await poller.stop()
        application.state.intraday_poller = None


def create_app() -> FastAPI:
    """Build the FastAPI application.

    V1 exposes the health check, user settings and the Sharpe / rebalance cost
    calculations. Routes are versioned under ``/api/v1`` so future endpoints can
    be added without breaking clients.
    """
    settings = Settings()
    is_production = settings.environment.strip().lower() == "production"

    application = FastAPI(
        title="DuDiligence API",
        version="0.1.0",
        description="Decision support only. Not financial advice.",
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
        lifespan=_lifespan,
    )

    @application.exception_handler(RequestValidationError)
    async def _validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "invalid input")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"detail": errors},
            headers={"Cache-Control": "no-store"},
        )

    @application.exception_handler(Exception)
    async def _unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
            headers={"Cache-Control": "no-store"},
        )

    # Middlewares wrap in reverse registration order, so CORSMiddleware runs outermost
    # and DatabaseBackendMiddleware runs closest to the router.
    application.add_middleware(DatabaseBackendMiddleware)
    application.add_middleware(BodySizeLimitMiddleware)
    application.add_middleware(
        RateLimitMiddleware, enabled=settings.rate_limit_enabled
    )
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.parsed_cors_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "X-Refresh-Token",
            "X-Database-Backend",
        ],
        expose_headers=["X-Database-Backend-Active", "X-Snapshot-Version"],
    )

    application.include_router(health_router, prefix=API_V1_PREFIX)
    application.include_router(settings_router, prefix=API_V1_PREFIX)
    application.include_router(risk_router, prefix=API_V1_PREFIX)
    application.include_router(rebalance_router, prefix=API_V1_PREFIX)
    application.include_router(data_router, prefix=API_V1_PREFIX)
    application.include_router(universe_router, prefix=API_V1_PREFIX)
    application.include_router(portfolio_router, prefix=API_V1_PREFIX)
    application.include_router(pnl_router, prefix=API_V1_PREFIX)
    application.include_router(optimize_router, prefix=API_V1_PREFIX)
    application.include_router(backtest_router, prefix=API_V1_PREFIX)
    application.include_router(v2_router, prefix=API_V1_PREFIX)
    application.include_router(intraday_router, prefix=API_V1_PREFIX)
    if os.getenv("STRATEGY_LAB_BETA_ENABLED", "true").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }:
        application.include_router(strategy_lab_router, prefix=API_V1_PREFIX)
    return application


app = create_app()
