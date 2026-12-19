from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.detection import (
    AccountDetection,
    AlertPage,
    ClusterDetail,
    ClusterList,
    DetectionMode,
    DetectionStatus,
    DetectionSummary,
    FingerprintResponse,
    HeatmapResponse,
    NetworkResponse,
    RunResponse,
    ScoredAccountPage,
)
from app.services import detection_result_service as results
from app.services.detection_service import request_detection
from app.services.simulation_service import require_active_simulation

router = APIRouter(prefix="/api/detection", tags=["detection"])

RiskLevel = Literal["low", "medium", "elevated", "high", "critical"]
MODE_HELP = "shared (all banks, pseudonymised) or single_bank (needs bank_id)"
BANK_HELP = "single_bank: the bank whose view to use. shared: optional filter on account bank."
THRESHOLD_HELP = "Flag threshold override (0-100). Defaults to FIN06_DETECTION_THRESHOLD."


def _threshold(threshold: float | None = Query(None, ge=0, le=100, description=THRESHOLD_HELP)) -> float:
    return results.threshold_or_default(threshold)


@router.post("/run", response_model=RunResponse, status_code=202)
def run_detection(db: Session = Depends(get_db)):
    """Queue detection for the active simulation (all scopes). Returns immediately; poll
    /api/detection/status. If a run is already queued or running it is returned instead."""
    simulation = require_active_simulation(db)
    batch, created = request_detection(db, simulation.simulation_id)
    body = RunResponse(
        batch_id=batch.batch_id, simulation_id=simulation.simulation_id, status=batch.status, created=created,
        message="Detection queued" if created else "Detection already queued or running for this simulation",
    )
    return JSONResponse(status_code=202 if created else 200, content=body.model_dump(mode="json"))


@router.get("/status", response_model=DetectionStatus)
def detection_status(threshold: float = Depends(_threshold), db: Session = Depends(get_db)):
    return results.status(db, threshold)


@router.get("/summary", response_model=DetectionSummary)
def detection_summary(
    visibility_mode: DetectionMode = Query("shared", description=MODE_HELP),
    bank_id: str | None = Query(None, description=BANK_HELP),
    threshold: float = Depends(_threshold),
    db: Session = Depends(get_db),
):
    return results.summary(db, results.resolve_scope(db, visibility_mode, bank_id), threshold)


@router.get("/accounts", response_model=ScoredAccountPage)
def scored_accounts(
    visibility_mode: DetectionMode = Query("shared", description=MODE_HELP),
    bank_id: str | None = Query(None, description=BANK_HELP),
    risk_level: RiskLevel | None = None,
    min_score: float | None = Query(None, ge=0, le=100),
    max_score: float | None = Query(None, ge=0, le=100),
    reason_code: str | None = Query(None, max_length=32),
    cluster_id: str | None = Query(None, max_length=16),
    search: str | None = Query(None, max_length=64, description="Account or pseudonymous ID"),
    flagged_only: bool = False,
    sort: Literal["combined_desc", "combined_asc", "behaviour_desc", "graph_desc", "account_id"] = "combined_desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    threshold: float = Depends(_threshold),
    db: Session = Depends(get_db),
):
    scope = results.resolve_scope(db, visibility_mode, bank_id)
    return results.list_scored_accounts(
        db, scope, threshold=threshold, bank_id=bank_id, risk_level=risk_level, min_score=min_score,
        max_score=max_score, reason_code=reason_code, cluster_id=cluster_id, search=search,
        flagged_only=flagged_only, sort=sort, page=page, page_size=page_size,
    )


@router.get("/accounts/{account_id}", response_model=AccountDetection)
def account_detection(
    account_id: str,
    visibility_mode: DetectionMode = Query("shared", description=MODE_HELP),
    bank_id: str | None = Query(None, description=BANK_HELP),
    threshold: float = Depends(_threshold),
    db: Session = Depends(get_db),
):
    return results.account_detail(db, results.resolve_scope(db, visibility_mode, bank_id), account_id, threshold)


@router.get("/accounts/{account_id}/fingerprint", response_model=FingerprintResponse)
def account_fingerprint(
    account_id: str,
    visibility_mode: DetectionMode = Query("shared", description=MODE_HELP),
    bank_id: str | None = Query(None, description=BANK_HELP),
    db: Session = Depends(get_db),
):
    return results.fingerprint(db, results.resolve_scope(db, visibility_mode, bank_id), account_id)


@router.get("/accounts/{account_id}/network", response_model=NetworkResponse)
def account_network(
    account_id: str,
    visibility_mode: DetectionMode = Query("shared", description=MODE_HELP),
    bank_id: str | None = Query(None, description=BANK_HELP),
    hops: int = Query(1, ge=1, le=2),
    max_nodes: int = Query(60, ge=2, le=500),
    max_edges: int = Query(150, ge=1, le=2000),
    threshold: float = Depends(_threshold),
    db: Session = Depends(get_db),
):
    scope = results.resolve_scope(db, visibility_mode, bank_id)
    return results.network(db, scope, account_id, hops, max_nodes, max_edges, threshold)


@router.get("/heatmap", response_model=HeatmapResponse)
def risk_heatmap(
    visibility_mode: DetectionMode = Query("shared", description=MODE_HELP),
    bank_id: str | None = Query(None, description=BANK_HELP),
    threshold: float = Depends(_threshold),
    db: Session = Depends(get_db),
):
    return results.heatmap(db, results.resolve_scope(db, visibility_mode, bank_id), threshold, bank_id)


@router.get("/clusters", response_model=ClusterList)
def detected_clusters(
    visibility_mode: DetectionMode = Query("shared", description=MODE_HELP),
    bank_id: str | None = Query(None, description=BANK_HELP),
    include_all: bool = Query(False, description="Also list communities with elevated members but no supporting evidence"),
    db: Session = Depends(get_db),
):
    return results.clusters(db, results.resolve_scope(db, visibility_mode, bank_id), include_all)


@router.get("/clusters/{cluster_id}", response_model=ClusterDetail)
def cluster_detail(
    cluster_id: str,
    visibility_mode: DetectionMode = Query("shared", description=MODE_HELP),
    bank_id: str | None = Query(None, description=BANK_HELP),
    threshold: float = Depends(_threshold),
    db: Session = Depends(get_db),
):
    return results.cluster_detail(db, results.resolve_scope(db, visibility_mode, bank_id), cluster_id, threshold)


@router.get("/alerts", response_model=AlertPage)
def detection_alerts(
    visibility_mode: DetectionMode = Query("shared", description=MODE_HELP),
    bank_id: str | None = Query(None, description=BANK_HELP),
    risk_level: RiskLevel | None = None,
    reason_code: str | None = Query(None, max_length=32),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    threshold: float = Depends(_threshold),
    db: Session = Depends(get_db),
):
    """Accounts at or above the threshold in the latest completed batch run.
    This is a static analysis result, not real-time monitoring."""
    scope = results.resolve_scope(db, visibility_mode, bank_id)
    return results.alerts(db, scope, threshold=threshold, bank_id=bank_id, risk_level=risk_level,
                          reason_code=reason_code, page=page, page_size=page_size)
