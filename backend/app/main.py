from __future__ import annotations

import logging
import math
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.database import SessionLocal
from app.routers import ai, analytics, dictionaries, maintenance, offices, readings, system, tariffs
from app.seed_loader import init_and_seed_db
from app.services.analytics_engine import warmup_ml_pipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    with SessionLocal() as db:
        init_and_seed_db(db)
        warmup_ml_pipeline(db)
    yield


def _sanitize_non_finite_floats(value: Any) -> Any:
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return value
    if isinstance(value, dict):
        return {k: _sanitize_non_finite_floats(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_non_finite_floats(item) for item in value]
    return value


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Почта.ЭнергоПаспорт API (PostCode Challenge 2.0 — Трек 3)",
        version="1.0.0",
        description=(
            "Единая система цифровой паспортизации, энергоменеджмента (261-ФЗ / ГОСТ Р ИСО 50001) "
            "и управления эксплуатацией сети ОПС АО «Почта России»."
        ),
        lifespan=lifespan,
    )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        detail = _sanitize_non_finite_floats(jsonable_encoder(exc.errors()))
        return JSONResponse(status_code=422, content={"detail": detail})

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api_prefix = "/api/v1"
    app.include_router(system.router, prefix=api_prefix)
    app.include_router(offices.router, prefix=api_prefix)
    app.include_router(readings.router, prefix=api_prefix)
    app.include_router(analytics.router, prefix=api_prefix)
    app.include_router(maintenance.router, prefix=api_prefix)
    app.include_router(dictionaries.router, prefix=api_prefix)
    app.include_router(tariffs.router, prefix=api_prefix)
    app.include_router(ai.router, prefix=api_prefix)

    @app.get("/", tags=["System"])
    def root():
        return {
            "service": "Почта.ЭнергоПаспорт API",
            "version": "1.0.0",
            "docs": "/docs",
            "health": "/api/v1/health",
        }

    return app


app = create_app()
