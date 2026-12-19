"""Generate, persist and activate simulations.

Generation runs fully in memory first. All rows are then written in one database
transaction that also switches the active flag, so a failed run leaves the previous
simulation active and untouched.
"""

import logging
import math
import threading
import time
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session

from app.core.config import AMOUNT_UNIT, CURRENCY, Settings
from app.core.errors import AppError
from app.database.models import Account, Bank, GroundTruth, Simulation, Transaction
from app.generator.simulation import GeneratedDataset, generate_dataset
from app.generator.transaction_generator import GenerationConfigError
from app.schemas.simulation import GenerateResponse, SimulationConfig, SimulationMeta

logger = logging.getLogger("fin06")
_generation_lock = threading.Lock()
_last_generation: float | None = None  # time.monotonic() of the last finished generation


def generation_limits(settings: Settings) -> dict[str, dict[str, int | float]]:
    """Allowed range of each numeric generator field, read from the request schema, with
    the public demo's lower maxima applied."""
    limits: dict[str, dict[str, int | float]] = {}
    for name, field in SimulationConfig.model_fields.items():
        bounds = {}
        for rule in field.metadata:
            if hasattr(rule, "ge"):
                bounds["min"] = rule.ge
            if hasattr(rule, "le"):
                bounds["max"] = rule.le
        if bounds:
            limits[name] = bounds
    if settings.demo_mode:
        limits["account_count"]["max"] = min(limits["account_count"]["max"], settings.demo_max_accounts)
        limits["transaction_count"]["max"] = min(
            limits["transaction_count"]["max"], settings.demo_max_transactions
        )
    return limits


def _check_demo_rules(config: SimulationConfig, settings: Settings) -> None:
    """Public demo only: reject large datasets and generations in quick succession."""
    if not settings.demo_mode:
        return
    if (
        config.account_count > settings.demo_max_accounts
        or config.transaction_count > settings.demo_max_transactions
    ):
        raise AppError(
            422,
            "demo_limit_exceeded",
            f"The public demo accepts up to {settings.demo_max_accounts:,} accounts and "
            f"{settings.demo_max_transactions:,} transactions. Run SENTRY locally for larger datasets.",
            {"max_accounts": settings.demo_max_accounts, "max_transactions": settings.demo_max_transactions},
        )
    if _last_generation is not None:
        wait = settings.demo_generation_cooldown_seconds - (time.monotonic() - _last_generation)
        if wait > 0:
            seconds = math.ceil(wait)
            raise AppError(
                429,
                "generation_cooldown",
                f"The public demo allows one new dataset every "
                f"{settings.demo_generation_cooldown_seconds} seconds. Try again in {seconds} seconds.",
                {"retry_after_seconds": seconds},
            )


def get_active_simulation(db: Session) -> Simulation | None:
    return db.scalar(select(Simulation).where(Simulation.is_active.is_(True)))


def require_active_simulation(db: Session) -> Simulation:
    simulation = get_active_simulation(db)
    if simulation is None:
        raise AppError(503, "no_active_simulation", "No active simulation. Generate one first.")
    return simulation


def to_meta(simulation: Simulation) -> SimulationMeta:
    cfg = simulation.configuration
    return SimulationMeta(
        simulation_id=simulation.simulation_id,
        seed=simulation.seed,
        bank_count=simulation.bank_count,
        account_count=simulation.account_count,
        transaction_count=simulation.transaction_count,
        mule_percentage=simulation.mule_percentage,
        simulation_days=simulation.simulation_days,
        enabled_patterns=cfg["enabled_patterns"],
        reference_date=datetime.fromisoformat(cfg["reference_date"]),
        period_start=datetime.fromisoformat(cfg["period_start"]),
        period_end=datetime.fromisoformat(cfg["period_end"]),
        currency=CURRENCY,
        amount_unit=AMOUNT_UNIT,
        created_at=simulation.created_at,
        is_active=simulation.is_active,
    )


def _persist(db: Session, dataset: GeneratedDataset, settings: Settings) -> Simulation:
    simulation_id = uuid.uuid4().hex
    cfg = dataset.config
    configuration = {
        **cfg,
        "reference_date": settings.simulation_reference_date.isoformat(),
        "period_start": dataset.period_start.isoformat(),
        "period_end": dataset.period_end.isoformat(),
    }
    simulation = Simulation(
        simulation_id=simulation_id,
        seed=cfg["seed"],
        bank_count=cfg["bank_count"],
        account_count=len(dataset.accounts),
        transaction_count=len(dataset.transactions),
        mule_percentage=cfg["mule_percentage"],
        simulation_days=cfg["simulation_days"],
        configuration=configuration,
        created_at=datetime.now(UTC).replace(tzinfo=None, microsecond=0),
        is_active=False,
    )
    try:
        db.add(simulation)
        db.flush()

        def tagged(rows):
            return [{**row, "simulation_id": simulation_id} for row in rows]

        db.execute(insert(Bank), tagged(dataset.banks))
        db.execute(insert(Account), tagged(dataset.accounts))
        db.execute(insert(Transaction), tagged(dataset.transactions))
        db.execute(insert(GroundTruth), tagged(dataset.ground_truth))
        db.execute(update(Simulation).where(Simulation.is_active.is_(True)).values(is_active=False))
        db.execute(
            update(Simulation)
            .where(Simulation.simulation_id == simulation_id)
            .values(is_active=True)
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(simulation)
    return simulation


def _prune_inactive(db: Session, keep: int) -> None:
    inactive = db.scalars(
        select(Simulation.simulation_id)
        .where(Simulation.is_active.is_(False))
        .order_by(Simulation.created_at.desc(), Simulation.simulation_id)
    ).all()
    stale = inactive[keep:]
    if not stale:
        return
    from app.services.detection_service import delete_detection_for_simulations

    delete_detection_for_simulations(db, list(stale))
    for model in (GroundTruth, Transaction, Account, Bank, Simulation):
        db.execute(delete(model).where(model.simulation_id.in_(stale)))
    db.commit()


def create_simulation(
    db: Session, config: SimulationConfig, settings: Settings, *, by_visitor: bool = True
) -> GenerateResponse:
    """by_visitor=False (startup) skips the demo rules and does not start the demo cooldown."""
    global _last_generation
    if not _generation_lock.acquire(blocking=False):
        raise AppError(409, "generation_in_progress", "Another simulation is being generated.")
    try:
        if by_visitor:
            _check_demo_rules(config, settings)
        started = time.perf_counter()
        try:
            dataset = generate_dataset(
                config, settings.simulation_reference_date, settings.pseudonym_secret
            )
        except GenerationConfigError as exc:
            raise AppError(422, "invalid_configuration", str(exc)) from exc
        simulation = _persist(db, dataset, settings)
        duration = time.perf_counter() - started
        if by_visitor:
            _last_generation = time.monotonic()
        _prune_inactive(db, settings.keep_inactive_simulations)
        logger.info("Generated simulation %s in %.2fs", simulation.simulation_id, duration)
        from app.services import comparison_cache

        comparison_cache.clear()  # a new active simulation: cached comparisons are stale
        if settings.detection_auto_run:
            from app.services.detection_service import request_detection

            request_detection(db, simulation.simulation_id)
        return GenerateResponse(
            **to_meta(simulation).model_dump(), generation_duration_seconds=round(duration, 3)
        )
    finally:
        _generation_lock.release()


def ensure_active_simulation(db: Session, settings: Settings) -> Simulation:
    """First start: generate the default dataset. Later starts: keep existing data."""
    simulation = get_active_simulation(db)
    if simulation is not None:
        logger.info("Using existing active simulation %s", simulation.simulation_id)
        return simulation
    logger.info("No active simulation found; generating the default dataset")
    create_simulation(db, SimulationConfig(), settings, by_visitor=False)
    return require_active_simulation(db)
