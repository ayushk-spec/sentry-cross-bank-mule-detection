"""Audit log API (Phase 5). Read and export only: there is deliberately no route that edits,
replaces or deletes an audit event. Static paths are declared before /{event_id}."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.identity import Analyst, get_current_analyst
from app.database.connection import get_db
from app.schemas.audit import AuditEventOut, AuditPage, AuditSummary
from app.schemas.review import Priority, ReviewStatus, VisibilityMode
from app.services import audit_service, export_service
from app.services.audit_service import EVENT_TYPES, AuditFilters
from app.services.review_service import resolve_simulation

router = APIRouter(prefix="/api/audit", tags=["audit"])

EventType = Literal[EVENT_TYPES]  # type: ignore[valid-type]


def _filters(
    simulation_id: str | None = Query(None, max_length=64, description="Defaults to the active simulation"),
    all_simulations: bool = Query(False, description="Include every simulation, including pruned ones"),
    detection_run_id: str | None = Query(None, max_length=32),
    account_id: str | None = Query(None, max_length=24),
    case_id: str | None = Query(None, max_length=16),
    bank_id: str | None = Query(None, max_length=16),
    analyst_id: str | None = Query(None, max_length=32),
    event_type: EventType | None = None,
    previous_status: ReviewStatus | None = None,
    updated_status: ReviewStatus | None = None,
    priority: Priority | None = None,
    visibility_mode: VisibilityMode | None = None,
    start: datetime | None = Query(None, description="ISO 8601, inclusive; naive values are UTC"),
    end: datetime | None = Query(None, description="ISO 8601, inclusive; naive values are UTC"),
    db: Session = Depends(get_db),
) -> AuditFilters:
    f = AuditFilters(
        simulation_id=None if all_simulations else resolve_simulation(db, simulation_id),
        all_simulations=all_simulations, detection_run_id=detection_run_id, account_id=account_id, case_id=case_id,
        bank_id=bank_id, analyst_id=analyst_id, event_type=event_type, previous_status=previous_status,
        updated_status=updated_status, priority=priority, visibility_mode=visibility_mode, start=start, end=end,
    )
    return f.validate()


@router.get("", response_model=AuditPage)
def list_events(
    filters: AuditFilters = Depends(_filters),
    order: Literal["newest", "oldest"] = "newest",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Audit events, newest first by default."""
    return audit_service.list_events(db, filters, page, page_size, newest_first=order == "newest")


@router.get("/summary", response_model=AuditSummary)
def audit_summary(filters: AuditFilters = Depends(_filters), db: Session = Depends(get_db)):
    """Event totals (events) and distinct-case counts (cases), plus recent activity."""
    return audit_service.summary(db, filters)


@router.get("/export", response_class=Response,
            responses={200: {"content": {"text/csv": {}}, "description": "UTF-8 CSV with BOM"}})
def export_csv(
    filters: AuditFilters = Depends(_filters),
    dataset: Literal["events", "decisions"] = Query("events", description="Audit events or review decisions"),
    analyst: Analyst = Depends(get_current_analyst),
    db: Session = Depends(get_db),
):
    """Download the filtered audit log (or review decisions) as CSV. Pass case_id for one
    case's history. Each export is itself recorded as a REPORT_EXPORTED event."""
    content, name, rows = export_service.export(db, filters, dataset, analyst)
    return Response(content=content, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "X-Export-Rows": str(rows)})


@router.get("/cases/{case_id}", response_model=list[AuditEventOut])
def case_history(case_id: str, db: Session = Depends(get_db)):
    """Chronological history of one case."""
    return audit_service.case_history(db, case_id)


@router.get("/accounts/{account_id}", response_model=list[AuditEventOut])
def account_history(
    account_id: str,
    simulation_id: str | None = Query(None, max_length=64, description="Defaults to the active simulation"),
    db: Session = Depends(get_db),
):
    """Chronological review history of an account within one simulation."""
    return audit_service.account_history(db, resolve_simulation(db, simulation_id), account_id)


@router.get("/{event_id}", response_model=AuditEventOut)
def audit_event(event_id: str, db: Session = Depends(get_db)):
    return audit_service.get_event(db, event_id)
