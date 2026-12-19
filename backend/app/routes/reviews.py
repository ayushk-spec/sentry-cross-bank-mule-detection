"""Human review API (Phase 5). Simulation only: no action here touches real accounts,
contacts a bank or changes detection scores or synthetic labels."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.core.identity import Analyst, get_current_analyst
from app.database.connection import get_db
from app.schemas.review import (
    AccountReview,
    ActionResult,
    CaseDetail,
    CasePage,
    DismissRequest,
    EscalateRequest,
    NoteOut,
    NoteRequest,
    NoteResult,
    Priority,
    PriorityRequest,
    ReasonCatalogue,
    ReopenRequest,
    ReviewStatus,
    ReviewSummary,
    RiskLevel,
    StartReviewRequest,
    VisibilityMode,
)
from app.services import review_service as reviews
from app.services.review_service import CaseFilters

router = APIRouter(prefix="/api/reviews", tags=["reviews"])

SIM_HELP = "Defaults to the active simulation. Pass an older ID to read its (read-only) history."
SCOPE_HELP = "current: cases from the simulation's current detection batch. all: every batch."
IDEMPOTENCY_HELP = ("Optional client-generated key. Retrying with the same key and body returns the original "
                    "result instead of acting twice; the same key with a different body gets 409.")
CaseId = str


def _idempotency(idempotency_key: str | None = Header(None, alias="Idempotency-Key", min_length=8, max_length=80,
                                                       description=IDEMPOTENCY_HELP)) -> str | None:
    return idempotency_key


def _filters(
    simulation_id: str | None = Query(None, max_length=64, description=SIM_HELP),
    run_scope: Literal["current", "all"] = Query("current", description=SCOPE_HELP),
    bank_id: str | None = Query(None, max_length=16),
    visibility_mode: VisibilityMode | None = None,
) -> CaseFilters:
    return CaseFilters(simulation_id=simulation_id, run_scope=run_scope, bank_id=bank_id, visibility_mode=visibility_mode)


@router.get("/reasons", response_model=ReasonCatalogue)
def review_reasons():
    """Dismissal, escalation and reopening reasons, priorities and allowed transitions."""
    return reviews.reason_catalogue()


@router.get("/summary", response_model=ReviewSummary)
def review_summary(filters: CaseFilters = Depends(_filters), db: Session = Depends(get_db)):
    return reviews.summary(db, filters)


@router.get("/cases", response_model=CasePage)
def list_cases(
    filters: CaseFilters = Depends(_filters),
    detection_run_id: str | None = Query(None, max_length=32),
    account_id: str | None = Query(None, max_length=24),
    status: ReviewStatus | None = None,
    risk_level: RiskLevel | None = Query(None, description="Risk category of the detection snapshot"),
    priority: Priority | None = None,
    analyst_id: str | None = Query(None, max_length=32, description="Assigned analyst"),
    created_from: datetime | None = Query(None, description="ISO 8601; naive values are UTC"),
    created_to: datetime | None = Query(None, description="ISO 8601; naive values are UTC"),
    sort: Literal["risk_desc", "risk_asc", "created_desc", "created_asc", "updated_desc", "case_id"] = "risk_desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    filters.detection_run_id, filters.account_id, filters.status = detection_run_id, account_id, status
    filters.risk_level, filters.priority, filters.analyst_id = risk_level, priority, analyst_id
    filters.created_from, filters.created_to = created_from, created_to
    return reviews.list_cases(db, filters, sort, page, page_size)


@router.get("/cases/{case_id}", response_model=CaseDetail)
def case_detail(case_id: CaseId, db: Session = Depends(get_db)):
    """Case, detection evidence snapshot, decisions, notes, audit history and allowed actions."""
    return reviews.case_detail(db, case_id)


@router.get("/accounts/{account_id}", response_model=AccountReview)
def account_review(
    account_id: str,
    simulation_id: str | None = Query(None, max_length=64, description=SIM_HELP),
    visibility_mode: VisibilityMode = "shared",
    bank_id: str | None = Query(None, max_length=16, description="Required for single_bank"),
    detection_run_id: str | None = Query(None, max_length=32, description="A specific run; default the current one"),
    db: Session = Depends(get_db),
):
    """The account's review case in one detection context. Read-only: never opens a case."""
    return reviews.account_review(db, account_id, simulation_id, visibility_mode, bank_id, detection_run_id)


@router.post("/cases/{case_id}/start", response_model=ActionResult)
def start_review(case_id: CaseId, body: StartReviewRequest, analyst: Analyst = Depends(get_current_analyst),
                 key: str | None = Depends(_idempotency), db: Session = Depends(get_db)):
    """PENDING or REOPENED -> UNDER_REVIEW, assigned to the current analyst."""
    return reviews.perform_action(db, case_id, "start", body, analyst, key)


@router.post("/cases/{case_id}/dismiss", response_model=ActionResult)
def dismiss_case(case_id: CaseId, body: DismissRequest, analyst: Analyst = Depends(get_current_analyst),
                 key: str | None = Depends(_idempotency), db: Session = Depends(get_db)):
    """Close the alert as not needing further investigation. Scores and labels are unchanged."""
    return reviews.perform_action(db, case_id, "dismiss", body, analyst, key)


@router.post("/cases/{case_id}/escalate", response_model=ActionResult)
def escalate_case(case_id: CaseId, body: EscalateRequest, analyst: Analyst = Depends(get_current_analyst),
                  key: str | None = Depends(_idempotency), db: Session = Depends(get_db)):
    """Mark the case for further (simulated) investigation. Nothing is sent anywhere."""
    return reviews.perform_action(db, case_id, "escalate", body, analyst, key)


@router.post("/cases/{case_id}/reopen", response_model=ActionResult)
def reopen_case(case_id: CaseId, body: ReopenRequest, analyst: Analyst = Depends(get_current_analyst),
                key: str | None = Depends(_idempotency), db: Session = Depends(get_db)):
    """DISMISSED or ESCALATED -> REOPENED. Earlier decisions are kept."""
    return reviews.perform_action(db, case_id, "reopen", body, analyst, key)


@router.post("/cases/{case_id}/priority", response_model=ActionResult)
def change_priority(case_id: CaseId, body: PriorityRequest, analyst: Analyst = Depends(get_current_analyst),
                    key: str | None = Depends(_idempotency), db: Session = Depends(get_db)):
    """Change the priority of an ESCALATED case."""
    return reviews.perform_action(db, case_id, "change_priority", body, analyst, key)


@router.post("/cases/{case_id}/notes", response_model=NoteResult, status_code=201)
def add_note(case_id: CaseId, body: NoteRequest, analyst: Analyst = Depends(get_current_analyst),
             key: str | None = Depends(_idempotency), db: Session = Depends(get_db)):
    """Append a plain-text note (max 2,000 characters). Notes are never edited; reference an
    earlier note to correct it."""
    return reviews.add_note(db, case_id, body, analyst, key)


@router.get("/cases/{case_id}/notes", response_model=list[NoteOut])
def list_notes(case_id: CaseId, db: Session = Depends(get_db)):
    """Notes in chronological order."""
    return reviews.notes_for(db, case_id)
