from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.comparison import (
    AccountComparisonDetail,
    AccountComparisonPage,
    BankComparisonList,
    ClusterComparisonDetail,
    ClusterComparisonList,
    ComparisonStatus,
    ComparisonStatusResponse,
    ComparisonSummary,
    HighlightList,
    NetworkComparison,
)
from app.services import cluster_comparison, comparison_service
from app.services.comparison_context import ComparisonContext, require_available, require_bank, resolve_context
from app.services.detection_result_service import threshold_or_default

router = APIRouter(prefix="/api/comparison", tags=["comparison"])

RiskLevel = Literal["low", "medium", "elevated", "high", "critical"]
Sort = Literal["risk_delta_desc", "risk_delta_asc", "shared_score_desc", "single_bank_score_desc",
               "graph_delta_desc", "account_id"]
SIM_HELP = "Optional guard: must equal the active simulation, otherwise 409 simulation_mismatch."
THRESHOLD_HELP = "Flag threshold (0-100) applied to BOTH views. Defaults to FIN06_DETECTION_THRESHOLD."
ACCOUNT_HELP = "Account ID or pseudonymous ID."


def _threshold(threshold: float | None = Query(None, ge=0, le=100, description=THRESHOLD_HELP)) -> float:
    return threshold_or_default(threshold)


def _context(simulation_id: str | None = Query(None, max_length=64, description=SIM_HELP),
             db: Session = Depends(get_db)) -> ComparisonContext:
    return resolve_context(db, simulation_id)


def _ready(ctx: ComparisonContext = Depends(_context)) -> ComparisonContext:
    require_available(ctx)
    return ctx


@router.get("/status", response_model=ComparisonStatusResponse)
def comparison_status(ctx: ComparisonContext = Depends(_context), threshold: float = Depends(_threshold),
                      db: Session = Depends(get_db)):
    """Whether compatible single-bank and shared results exist for the active simulation."""
    return comparison_service.status(db, ctx, threshold)


@router.get("/summary", response_model=ComparisonSummary)
def comparison_summary(
    bank_id: str | None = Query(None, description="Selected-bank comparison: that bank's own accounts only"),
    ctx: ComparisonContext = Depends(_ready), threshold: float = Depends(_threshold), db: Session = Depends(get_db),
):
    return comparison_service.summary(db, ctx, threshold, bank_id)


@router.get("/accounts", response_model=AccountComparisonPage)
def compared_accounts(
    bank_id: str | None = None,
    account_id: str | None = Query(None, max_length=64, description="Part of an account or pseudonymous ID"),
    status: ComparisonStatus | None = None,
    min_delta: float | None = Query(None, ge=-100, le=100, description="Minimum risk_delta"),
    max_delta: float | None = Query(None, ge=-100, le=100, description="Maximum risk_delta"),
    risk_level: RiskLevel | None = Query(None, description="Shared-view risk level"),
    single_bank_risk_level: RiskLevel | None = None,
    shared_flagged: bool | None = None,
    single_bank_flagged: bool | None = None,
    sort: Sort = "risk_delta_desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    ctx: ComparisonContext = Depends(_ready), threshold: float = Depends(_threshold), db: Session = Depends(get_db),
):
    return comparison_service.list_accounts(
        db, ctx, threshold=threshold, bank_id=bank_id, account_id=account_id, status=status, min_delta=min_delta,
        max_delta=max_delta, risk_level=risk_level, single_bank_risk_level=single_bank_risk_level,
        shared_flagged=shared_flagged, single_bank_flagged=single_bank_flagged, sort=sort, page=page,
        page_size=page_size,
    )


@router.get("/newly-flagged", response_model=AccountComparisonPage)
def newly_flagged(
    bank_id: str | None = None,
    sort: Sort = "shared_score_desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    ctx: ComparisonContext = Depends(_ready), threshold: float = Depends(_threshold), db: Session = Depends(get_db),
):
    """Accounts below the threshold in their own bank's view and at or above it in the shared view."""
    return comparison_service.list_accounts(
        db, ctx, threshold=threshold, bank_id=bank_id, account_id=None, status="NEWLY_FLAGGED", min_delta=None,
        max_delta=None, risk_level=None, single_bank_risk_level=None, shared_flagged=None,
        single_bank_flagged=None, sort=sort, page=page, page_size=page_size,
    )


@router.get("/accounts/{account_id}", response_model=AccountComparisonDetail)
def compared_account(account_id: str, ctx: ComparisonContext = Depends(_ready),
                     threshold: float = Depends(_threshold), db: Session = Depends(get_db)):
    """Both views' scores, reasons, components and an evidence-based explanation. Accepts
    an account ID or a pseudonymous ID."""
    return comparison_service.account_detail(db, ctx, account_id, threshold)


@router.get("/accounts/{account_id}/network", response_model=NetworkComparison)
def compared_network(
    account_id: str,
    depth: int = Query(2, ge=1, le=3),
    max_nodes: int = Query(80, ge=2, le=400),
    max_edges: int = Query(200, ge=1, le=2000),
    ctx: ComparisonContext = Depends(_ready), threshold: float = Depends(_threshold), db: Session = Depends(get_db),
):
    """The account's neighbourhood in its own bank's view and in the shared view, cut by
    one shared ranking so the single-bank graph is always a subset of the shared graph."""
    return comparison_service.account_network(db, ctx, account_id, depth, max_nodes, max_edges, threshold)


@router.get("/clusters", response_model=ClusterComparisonList)
def compared_clusters(
    bank_id: str | None = Query(None, description="Only clusters with suspicious members from this bank"),
    ctx: ComparisonContext = Depends(_ready), threshold: float = Depends(_threshold), db: Session = Depends(get_db),
):
    require_bank(ctx, bank_id)
    data = cluster_comparison.cluster_comparison(db, ctx, threshold, bank_id)
    return {"scope": comparison_service._scope(ctx), "threshold": threshold, **data}


@router.get("/clusters/{cluster_id}", response_model=ClusterComparisonDetail)
def compared_cluster(
    cluster_id: str,
    max_edges: int = Query(300, ge=1, le=3000),
    ctx: ComparisonContext = Depends(_ready), threshold: float = Depends(_threshold), db: Session = Depends(get_db),
):
    """A shared-view cluster with its members' scores in both views, matching single-bank
    groups and internal transfers. cluster_id is a shared-run community ID."""
    data = cluster_comparison.cluster_detail(db, ctx, cluster_id, threshold, max_edges)
    return {"scope": comparison_service._scope(ctx), "threshold": threshold, **data}


@router.get("/banks", response_model=BankComparisonList)
def compared_banks(ctx: ComparisonContext = Depends(_ready), threshold: float = Depends(_threshold),
                   db: Session = Depends(get_db)):
    return comparison_service.banks(db, ctx, threshold)


@router.get("/highlights", response_model=HighlightList)
def comparison_highlights(ctx: ComparisonContext = Depends(_ready), threshold: float = Depends(_threshold),
                          db: Session = Depends(get_db)):
    """Real examples from the active simulation, picked by score changes only. Empty when
    nothing qualifies."""
    return comparison_service.highlights(db, ctx, threshold)
