"""FastAPI application entry point.

Run from the backend folder:  uvicorn app.main:app --reload
"""

import logging
import os
import threading
import time
from contextlib import asynccontextmanager

import httpx

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import APP_NAME, APP_VERSION, get_settings
from app.core.errors import register_error_handlers
from app.database.connection import SessionLocal, get_db, init_db
from app.routes import accounts, audit, comparison, detection, evaluation, overview, reviews, simulation, transactions
from app.schemas.overview import HealthResponse
from app.services.detection_service import ensure_detection, recover_stale_batches
from app.services.review_service import sync_active_simulation
from app.services.simulation_service import ensure_active_simulation, generation_limits, get_active_simulation

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("fin06")

# Pages call these first; building the comparison table is the slow step after a restart.
_WARM_PATHS = (
    "/api/comparison/summary",
    "/api/comparison/highlights",
    "/api/comparison/banks",
    "/api/comparison/clusters",
    "/api/comparison/accounts",
    "/api/evaluation/comparison",
)


def _warm_caches() -> None:
    """Public demo only: request the comparison pages' data once after startup, so the first
    visitor after a free server wakes does not wait for the caches to be built. Read-only."""
    base = f"http://127.0.0.1:{os.environ.get('PORT', '8000')}"
    started = time.perf_counter()
    try:
        with httpx.Client(base_url=base, timeout=600) as client:
            for _ in range(120):  # wait until the server accepts requests
                try:
                    if client.get("/api/detection/status").json().get("status") == "completed":
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(1)
            for path in _WARM_PATHS:
                client.get(path)
        logger.info("Warmed comparison caches in %.1fs", time.perf_counter() - started)
    except Exception:  # noqa: BLE001 - warming is best effort
        logger.warning("Could not warm comparison caches", exc_info=True)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    if settings.pseudonym_secret == "dev-only-change-me":
        logger.warning("FIN06_PSEUDONYM_SECRET is the development default; set it in .env")
    if settings.demo_mode:
        logger.info(
            "Demo mode: datasets up to %d accounts and %d transactions",
            settings.demo_max_accounts,
            settings.demo_max_transactions,
        )
    init_db()
    with SessionLocal() as db:
        recovered = recover_stale_batches(db)
        if recovered:
            logger.warning("Marked %d interrupted detection batch(es) as failed", recovered)
        simulation = get_active_simulation(db)
        if simulation is None and settings.auto_generate_on_startup:
            simulation = ensure_active_simulation(db, settings)
        if simulation is not None and settings.detection_auto_run:
            ensure_detection(db, simulation.simulation_id)
        try:  # open review cases for a completed batch that has none yet (idempotent)
            opened = sync_active_simulation(db)
            if opened:
                logger.info("Opened %d review case(s) for the current detection batch", opened)
        except Exception:  # noqa: BLE001 - review cases must never block startup
            logger.exception("Could not open review cases at startup")
    if settings.demo_mode:
        threading.Thread(target=_warm_caches, name="warm-caches", daemon=True).start()
    yield


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description="Simulated financial intelligence platform. All data is synthetic.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_origin_regex=get_settings().cors_origin_regex,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Export-Rows"],
)
register_error_handlers(app)


@app.get("/api/health", response_model=HealthResponse, tags=["health"])
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        simulation = get_active_simulation(db)
        database = "ok"
    except Exception:  # report, don't crash, on database trouble
        simulation, database = None, "error"
    return HealthResponse(
        status="ok" if database == "ok" else "degraded",
        app=APP_NAME,
        version=APP_VERSION,
        simulation_mode=True,
        database=database,
        active_simulation_id=simulation.simulation_id if simulation else None,
        demo_mode=get_settings().demo_mode,
        generation_limits=generation_limits(get_settings()),
    )


app.include_router(simulation.router)
app.include_router(overview.router)
app.include_router(accounts.router)
app.include_router(transactions.router)
app.include_router(detection.router)
app.include_router(comparison.router)
app.include_router(evaluation.router)
app.include_router(reviews.router)
app.include_router(audit.router)
