from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import SessionLocal
from .ratelimit import RateLimitMiddleware
from .routers import admin, auth, game, public, strategy
from .services.seed import bootstrap

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


log = logging.getLogger("chartarena")


def _run_bootstrap() -> None:
    try:
        with SessionLocal() as db:
            bootstrap(db)
    except Exception:  # pragma: no cover - logged for the operator
        log.exception("Bootstrap failed")
        raise


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    s.check_production()
    if s.bootstrap_in_background:
        threading.Thread(target=_run_bootstrap, name="bootstrap", daemon=True).start()
    else:
        _run_bootstrap()
    yield


def create_app(run_bootstrap: bool = True) -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="ChartArena API",
        version="1.0.0",
        description="Skill-based market prediction game. Educational only — not trading advice.",
        lifespan=lifespan if run_bootstrap else None,
    )
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip().rstrip("/") for o in s.cors_origins.split(",") if o.strip()],
        allow_origin_regex=s.cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for r in (auth.router, game.router, public.router, admin.router, strategy.router):
        app.include_router(r)
    return app


app = create_app()
