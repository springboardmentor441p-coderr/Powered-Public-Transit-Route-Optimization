"""FastAPI application entry point for RouteRanker."""

from contextlib import asynccontextmanager
import logging
import time
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from routeranker.api.routes import (
    dashboard,
    health,
    network,
    optimization,
    predictions,
    routes,
    scenarios,
    traffic,
    vehicles,
)
from routeranker.api.schemas import ErrorResponse
from routeranker.api.services.application_service import ApplicationService

logger = logging.getLogger("routeranker.api")


def create_app(service: ApplicationService | None = None) -> FastAPI:
    """Create and configure the RouteRanker FastAPI application."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        svc = service or ApplicationService()
        if not svc.dataset_ready:
            svc.initialize()
        app.state.service = svc
        try:
            yield
        finally:
            svc.shutdown()

    app = FastAPI(
        title="RouteRanker API",
        description="AI-Powered Public Transit Network Evaluation, Routing & Optimization Backend",
        version=ApplicationService.BACKEND_VERSION,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_logging_middleware(request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        logger.info("%s %s -> %s (%.2f ms)", request.method, request.url.path, response.status_code, ms)
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(
                error_code=f"HTTP_{exc.status_code}",
                message=str(exc.detail),
            ).model_dump(),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content=ErrorResponse(
                error_code="VALIDATION_ERROR",
                message="Request validation failed.",
                detail=exc.errors(),
            ).model_dump(),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        logger.exception("Unhandled API error: %s", exc)
        return JSONResponse(
            status_code=500,
            content=ErrorResponse(
                error_code="INTERNAL_SERVER_ERROR",
                message="An unexpected internal error occurred.",
            ).model_dump(),
        )

    prefix = "/api/v1"
    app.include_router(health.router, prefix=prefix)
    app.include_router(dashboard.router, prefix=prefix)
    app.include_router(network.router, prefix=prefix)
    app.include_router(routes.router, prefix=prefix)
    app.include_router(optimization.router, prefix=prefix)
    app.include_router(scenarios.router, prefix=prefix)
    app.include_router(traffic.router, prefix=prefix)
    app.include_router(predictions.router, prefix=prefix)
    app.include_router(vehicles.router, prefix=prefix)

    return app


app = create_app()

