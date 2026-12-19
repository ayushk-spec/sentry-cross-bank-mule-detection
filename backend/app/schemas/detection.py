"""Detection API schemas. Scores are 0-100. Amounts are integer paise.

A "detected cluster" is a Louvain community with supporting evidence. It is never a
verified fraud ring: verification needs the evaluation module (later phase)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.common import Page
from app.schemas.review import ReviewLink

DetectionMode = Literal["shared", "single_bank"]
RISK_LEVELS = ["low", "medium", "elevated", "high", "critical"]


class ScopeInfo(BaseModel):
    visibility_mode: DetectionMode
    bank_id: str | None
    run_id: str
    batch_id: str
    analysis_timestamp: datetime
    configuration_version: str
    completed_at: datetime | None


class ReasonBrief(BaseModel):
    code: str
    title: str
    severity: str


class ReasonOut(ReasonBrief):
    description: str
    source: str
    strength: float
    contribution: float
    is_primary: bool
    evidence: dict


class ScoredAccount(BaseModel):
    account_id: str
    pseudonymous_id: str
    bank_id: str
    account_type: str
    behaviour_score: float | None
    graph_score: float | None
    anomaly_score: float | None
    combined_score: float
    risk_level: str
    flagged: bool
    primary_reason: str | None
    cluster_id: str | None
    reasons: list[ReasonBrief]


class ScoredAccountPage(Page[ScoredAccount]):
    scope: ScopeInfo
    threshold: float


class ClusterSummary(BaseModel):
    cluster_id: str
    label: str = "Detected cluster (not a verified fraud ring)"
    community_size: int
    member_count: int
    bank_count: int
    bank_ids: list[str]
    transaction_count: int
    transaction_volume: int
    cluster_risk: float
    is_suspicious: bool
    supporting_evidence: dict


class AccountDetection(BaseModel):
    scope: ScopeInfo
    threshold: float
    account_id: str
    pseudonymous_id: str
    bank_id: str
    account_type: str
    behaviour_score: float | None
    graph_score: float | None
    anomaly_score: float | None
    combined_score: float
    risk_level: str
    flagged: bool
    evidence_complete: bool
    primary_reason: str | None
    reasons: list[ReasonOut]
    cluster_id: str | None
    community_size: int | None
    cluster: ClusterSummary | None
    component_scores: dict
    feature_values: dict
    # Phase 5: human review state of this account in this run (null when no case exists).
    # Review decisions never change the scores above.
    review: ReviewLink | None = None


class FingerprintResponse(BaseModel):
    scope: ScopeInfo
    account_id: str
    amount_unit: str
    historical: dict
    recent: dict
    changes: list[dict]
    history_sufficient: bool
    peak_activity_window: dict | None
    windows: dict


class NetworkNode(BaseModel):
    id: str  # account ID; pseudonymous ID for external accounts in single-bank mode
    account_id: str | None
    pseudonymous_id: str
    bank_id: str
    account_type: str
    external: bool
    scored: bool
    risk_score: float | None
    risk_level: str | None
    flagged: bool | None
    cluster_id: str | None
    hop: int
    is_center: bool


class NetworkEdge(BaseModel):
    id: str
    source: str
    target: str
    total_amount: int
    transaction_count: int
    first_timestamp: datetime
    last_timestamp: datetime
    cross_bank: bool


class NetworkResponse(BaseModel):
    scope: ScopeInfo
    center: str
    hops: int
    max_nodes: int
    max_edges: int
    truncated: bool
    nodes: list[NetworkNode]
    edges: list[NetworkEdge]


class HeatmapItem(BaseModel):
    account_id: str
    bank_id: str
    account_type: str
    combined_score: float
    risk_level: str
    flagged: bool
    cluster_id: str | None
    primary_reason: str | None
    # Phase 5: review status in this run, null when the account has no case. Colours and scores are unchanged.
    review_status: str | None = None
    case_id: str | None = None


class HeatmapCell(BaseModel):
    bank_id: str
    counts: dict[str, int]


class HeatmapResponse(BaseModel):
    scope: ScopeInfo
    threshold: float
    risk_levels: list[str]
    matrix: list[HeatmapCell]
    items: list[HeatmapItem]


class ClusterList(BaseModel):
    scope: ScopeInfo
    items: list[ClusterSummary]


class ClusterDetail(ClusterSummary):
    scope: ScopeInfo
    members: list[ScoredAccount]
    edges: list[NetworkEdge]


class Alert(BaseModel):
    alert_id: str
    account_id: str
    bank_id: str
    account_type: str
    risk_score: float
    risk_level: str
    reason_code: str | None
    reason_title: str | None
    cluster_id: str | None
    detected_at: datetime | None
    analysis_timestamp: datetime
    source: str = "batch_detection_run"


class AlertPage(Page[Alert]):
    scope: ScopeInfo
    threshold: float


class DetectionSummary(BaseModel):
    scope: ScopeInfo
    detection_status: str
    threshold: float
    total_scored_accounts: int
    flagged_accounts: int
    risk_distribution: dict[str, int]
    suspicious_clusters: int
    average_risk_score: float
    evidence_incomplete_accounts: int
    primary_reasons_of_flagged: dict[str, int]


class ScopeStatus(BaseModel):
    run_id: str
    visibility_mode: DetectionMode
    bank_id: str | None
    status: str
    execution_duration: float | None
    scored_accounts: int | None
    visible_transactions: int | None
    started_at: datetime | None
    completed_at: datetime | None
    error_message: str | None


class DetectionStatus(BaseModel):
    simulation_id: str
    status: str  # not_run | queued | running | completed | failed (latest batch)
    batch_id: str | None
    results_available: bool
    results_batch_id: str | None
    analysis_timestamp: datetime | None
    configuration_version: str | None
    threshold: float
    requested_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    execution_duration: float | None
    error_message: str | None
    available_modes: list[dict]
    completed_scopes: list[str]
    scopes: list[ScopeStatus]


class RunResponse(BaseModel):
    batch_id: str
    simulation_id: str
    status: str
    created: bool
    message: str
