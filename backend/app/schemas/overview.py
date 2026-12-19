"""Overview page and health schemas."""

from datetime import datetime

from pydantic import BaseModel


class ReviewOverview(BaseModel):
    batch_id: str
    total_cases: int
    pending: int
    under_review: int
    dismissed: int
    escalated: int
    reopened: int
    critical_escalations: int
    completion_percentage: float | None


class OverviewResponse(BaseModel):
    simulation_id: str
    simulation_mode: bool
    simulation_label: str
    currency: str
    amount_unit: str
    period_start: datetime
    period_end: datetime
    total_accounts: int
    total_transactions: int
    total_banks: int
    total_transaction_volume: int
    cross_bank_transactions: int
    cross_bank_percentage: float
    accounts_by_type: dict[str, int]
    # Detection (shared view). Null until a detection batch has completed.
    detection_status: str  # not_run | queued | running | completed | failed (latest batch)
    detection_results_available: bool
    detection_threshold: float
    flagged_accounts: int | None
    suspicious_clusters: int | None  # detected clusters, not verified fraud rings
    risk_distribution: dict[str, int] | None
    average_risk_score: float | None
    # Evaluation (Phase 4): shared view at the operational threshold, checked against the
    # synthetic ground truth. Null until detection results and labels are available.
    evaluation_available: bool
    rings_detected: int | None  # planted rings with at least one member flagged
    rings_missed: int | None  # planted rings with no member flagged
    verified_rings_detected: int | None  # planted rings matched by a detected suspicious cluster
    verified_rings_missed: int | None
    planted_rings: int | None
    precision: float | None
    recall: float | None
    f1_score: float | None
    false_positive_count: int | None
    false_negative_count: int | None
    # Human review (Phase 5): cases of the current detection batch, all views. Null until
    # detection has completed. Analyst decisions never change the evaluation fields above.
    review: ReviewOverview | None = None



class ActivityDay(BaseModel):
    date: str
    transaction_count: int
    transaction_volume: int
    cross_bank_count: int


class ActivityResponse(BaseModel):
    simulation_id: str
    currency: str
    amount_unit: str
    days: list[ActivityDay]


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    simulation_mode: bool
    database: str
    active_simulation_id: str | None
    # Public demo deployment: smaller generator limits (see generation_limits).
    demo_mode: bool = False
    # Allowed range of each generator field: {"account_count": {"min": 20, "max": 50000}, ...}
    generation_limits: dict[str, dict[str, int | float]] = {}
