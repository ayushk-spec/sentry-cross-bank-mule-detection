from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.transaction import TransactionPage, VisibilityMode
from app.services import transaction_service
from app.services.simulation_service import require_active_simulation

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


@router.get("", response_model=TransactionPage)
def list_transactions(
    visibility_mode: VisibilityMode = VisibilityMode.all,
    bank_id: str | None = Query(
        None,
        description="single_bank mode: the viewing bank (required). "
        "Other modes: only transactions involving this bank.",
    ),
    account_id: str | None = Query(
        None, description="Account ID, or pseudonymous ID in shared mode"
    ),
    date_from: date | None = None,
    date_to: date | None = Query(None, description="Inclusive"),
    amount_min: int | None = Query(None, ge=1, description="Paise"),
    amount_max: int | None = Query(None, ge=1, description="Paise"),
    cross_bank_only: bool = False,
    sort: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    sim = require_active_simulation(db)
    return transaction_service.list_transactions(
        db,
        sim.simulation_id,
        visibility_mode=visibility_mode,
        bank_id=bank_id,
        account_id=account_id,
        date_from=date_from,
        date_to=date_to,
        amount_min=amount_min,
        amount_max=amount_max,
        cross_bank_only=cross_bank_only,
        sort=sort,
        page=page,
        page_size=page_size,
    )
