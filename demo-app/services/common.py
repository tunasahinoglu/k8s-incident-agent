"""Shared setup for the demo services: config, fault injection, health and metrics."""

import asyncio
import logging
import os
import random
from collections.abc import Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator

# Probe and metrics endpoints are never slowed down or failed by fault injection,
# otherwise a latency fault would also look like a probe failure.
UNTOUCHED_PATHS = {"/healthz", "/readyz", "/metrics"}

# Kept at module level so the ballast stays referenced for the life of the process.
_memory_ballast: bytes = b""


def require_env(name: str) -> str:
    """Return a required env var or stop the process.

    Exiting at startup makes a missing setting show up as CrashLoopBackOff,
    which is what happens with real services that validate config early.
    """
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"missing required environment variable {name}")
    return value


def setup_logging(service: str) -> logging.Logger:
    logging.basicConfig(
        level=logging.INFO,
        format=f"%(asctime)s %(levelname)s {service} %(message)s",
    )
    # httpx logs every request at INFO, which would bury real errors in `kubectl logs`.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return logging.getLogger(service)


def allocate_memory_ballast(logger: logging.Logger) -> None:
    global _memory_ballast
    size_mb = int(os.environ.get("MEMORY_BALLAST_MB", "0"))
    if size_mb <= 0:
        return
    logger.info("allocating %d MB warm-up cache", size_mb)
    # Multiplying a bytes object writes every page, so the memory really counts
    # against the container limit (a zeroed bytearray might not).
    _memory_ballast = b"x" * (size_mb * 1024 * 1024)


def add_fault_injection(app: FastAPI, logger: logging.Logger) -> None:
    latency_ms = int(os.environ.get("FAULT_LATENCY_MS", "0"))
    error_rate = float(os.environ.get("FAULT_ERROR_RATE", "0"))

    @app.middleware("http")
    async def inject_faults(request: Request, call_next: Callable) -> Response:
        if request.url.path in UNTOUCHED_PATHS:
            return await call_next(request)
        if latency_ms > 0:
            await asyncio.sleep(latency_ms / 1000)
        if error_rate > 0 and random.random() < error_rate:
            logger.error("request to %s failed: internal error", request.url.path)
            return JSONResponse({"detail": "internal error"}, status_code=500)
        return await call_next(request)


def create_app(service: str, ready_check: Callable[[], bool] | None = None) -> FastAPI:
    """Build a FastAPI app with health endpoints, metrics and fault injection.

    `ready_check` returns False when the service cannot serve traffic yet.
    """
    logger = setup_logging(service)
    allocate_memory_ballast(logger)

    app = FastAPI(title=service)
    app.state.logger = logger
    app.state.version = os.environ.get("APP_VERSION", "dev")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        if ready_check is not None and not ready_check():
            return JSONResponse({"status": "not ready"}, status_code=503)
        return JSONResponse({"status": "ready", "version": app.state.version})

    # Fault middleware is added before the instrumentator so the metrics
    # middleware wraps it and records injected latency and errors.
    add_fault_injection(app, logger)
    Instrumentator(excluded_handlers=list(UNTOUCHED_PATHS)).instrument(app).expose(app)

    logger.info("starting version %s", app.state.version)
    return app
