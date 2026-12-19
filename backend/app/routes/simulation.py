from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.connection import get_db
from app.schemas.simulation import GenerateResponse, SimulationConfig, SimulationMeta
from app.services import simulation_service

router = APIRouter(prefix="/api/simulation", tags=["simulation"])


@router.post("/generate", response_model=GenerateResponse)
def generate(config: SimulationConfig | None = Body(None), db: Session = Depends(get_db)):
    """Generate and persist a new synthetic dataset, then make it the active one.
    An empty body uses the default configuration."""
    return simulation_service.create_simulation(db, config or SimulationConfig(), get_settings())


@router.get("/current", response_model=SimulationMeta)
def current(db: Session = Depends(get_db)):
    return simulation_service.to_meta(simulation_service.require_active_simulation(db))
