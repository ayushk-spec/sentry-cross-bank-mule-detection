from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.account import BankSummary
from app.schemas.overview import ActivityResponse, OverviewResponse
from app.services import overview_service
from app.services.simulation_service import require_active_simulation

router = APIRouter(prefix="/api", tags=["overview"])


@router.get("/overview", response_model=OverviewResponse)
def overview(db: Session = Depends(get_db)):
    return overview_service.get_overview(db, require_active_simulation(db))


@router.get("/overview/activity", response_model=ActivityResponse)
def activity(db: Session = Depends(get_db)):
    """Daily transaction count and volume for the activity chart."""
    return overview_service.get_activity(db, require_active_simulation(db))


@router.get("/banks", response_model=list[BankSummary])
def banks(db: Session = Depends(get_db)):
    return overview_service.get_banks(db, require_active_simulation(db))
