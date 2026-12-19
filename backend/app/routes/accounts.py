from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.account import AccountDetail, AccountPublic
from app.schemas.common import Page
from app.services import account_service
from app.services.simulation_service import require_active_simulation

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


@router.get("", response_model=Page[AccountPublic])
def list_accounts(
    bank_id: str | None = None,
    account_type: Literal["individual", "merchant", "payroll", "remittance"] | None = None,
    search: str | None = Query(None, max_length=64, description="Matches account or pseudonymous ID"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    sim = require_active_simulation(db)
    return account_service.list_accounts(
        db, sim.simulation_id, bank_id, account_type, search, page, page_size
    )


@router.get("/{account_id}", response_model=AccountDetail)
def account_detail(account_id: str, db: Session = Depends(get_db)):
    sim = require_active_simulation(db)
    return account_service.get_account_detail(db, sim.simulation_id, account_id)
