"""Human review schemas (Phase 5). Requests never carry an analyst, a risk score or a
status: the server supplies identity, evidence and the resulting status."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ReviewStatus = Literal["PENDING", "UNDER_REVIEW", "DISMISSED", "ESCALATED", "REOPENED"]
Priority = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
VisibilityMode = Literal["shared", "single_bank"]
RiskLevel = Literal["low", "medium", "elevated", "high", "critical"]
DecisionType = Literal["START_REVIEW", "DISMISS", "ESCALATE", "REOPEN", "PRIORITY_CHANGE"]
ReviewAction = Literal["start", "dismiss", "escalate", "reopen", "change_priority", "add_note"]

DismissReason = Literal[
    "LEGITIMATE_MERCHANT", "LEGITIMATE_PAYROLL", "NORMAL_REMITTANCE", "EXPECTED_ACTIVITY",
    "INSUFFICIENT_EVIDENCE", "DUPLICATE_ALERT", "OTHER",
]
EscalationReason = Literal[
    "SUSPICIOUS_RELATIONSHIPS", "BEHAVIOURAL_DEVIATION", "SUSPICIOUS_NETWORK", "COORDINATED_MULE_ACTIVITY",
    "UNEXPLAINED_PATTERNS", "FURTHER_INVESTIGATION", "OTHER",
]
ReopenReason = Literal["NEW_EVIDENCE", "DECISION_ERROR", "QUALITY_REVIEW", "SUPERVISOR_REQUEST", "OTHER"]

DISMISS_REASONS: dict[str, str] = {
    "LEGITIMATE_MERCHANT": "Legitimate merchant activity",
    "LEGITIMATE_PAYROLL": "Legitimate payroll distribution",
    "NORMAL_REMITTANCE": "Normal remittance behaviour",
    "EXPECTED_ACTIVITY": "Expected transaction activity",
    "INSUFFICIENT_EVIDENCE": "Insufficient suspicious evidence",
    "DUPLICATE_ALERT": "Duplicate alert",
    "OTHER": "Other",
}
ESCALATION_REASONS: dict[str, str] = {
    "SUSPICIOUS_RELATIONSHIPS": "Suspicious transaction relationships",
    "BEHAVIOURAL_DEVIATION": "Unusual behavioural deviation",
    "SUSPICIOUS_NETWORK": "Suspicious network connections",
    "COORDINATED_MULE_ACTIVITY": "Possible coordinated mule activity",
    "UNEXPLAINED_PATTERNS": "Unexplained transaction patterns",
    "FURTHER_INVESTIGATION": "Further investigation required",
    "OTHER": "Other",
}
REOPEN_REASONS: dict[str, str] = {
    "NEW_EVIDENCE": "New evidence available",
    "DECISION_ERROR": "Previous decision may be wrong",
    "QUALITY_REVIEW": "Quality assurance review",
    "SUPERVISOR_REQUEST": "Requested by a supervisor",
    "OTHER": "Other",
}
PRIORITY_LABELS = {"LOW": "Low", "MEDIUM": "Medium", "HIGH": "High", "CRITICAL": "Critical"}

NOTE_MAX = 2000
MEANINGFUL_MIN = 10  # escalation, reopening and priority changes need an explanation
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(value: str | None) -> str | None:
    """Plain text only: strip control characters (newlines and tabs are kept) and outer spaces."""
    if value is None:
        return None
    value = _CONTROL.sub("", value.replace("\r\n", "\n")).strip()
    return value or None


def meaningful_text(value: str) -> str:
    value = clean_text(value) or ""
    if len(value) < MEANINGFUL_MIN:
        raise ValueError(f"notes must explain the decision in at least {MEANINGFUL_MIN} characters")
    return value


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _VersionedRequest(_Request):
    expected_version: int = Field(..., ge=1, description="Case version the analyst saw; stale versions get 409")


class StartReviewRequest(_VersionedRequest):
    pass


class DismissRequest(_VersionedRequest):
    reason: DismissReason
    notes: str | None = Field(None, max_length=NOTE_MAX)

    @field_validator("notes")
    @classmethod
    def _clean(cls, v: str | None) -> str | None:
        return clean_text(v)

    @model_validator(mode="after")
    def _other_needs_notes(self):
        if self.reason == "OTHER" and not self.notes:
            raise ValueError("notes are required when the dismissal reason is OTHER")
        return self


class EscalateRequest(_VersionedRequest):
    reason: EscalationReason
    priority: Priority
    notes: str = Field(..., max_length=NOTE_MAX)

    @field_validator("notes")
    @classmethod
    def _meaningful(cls, v: str) -> str:
        return meaningful_text(v)


class ReopenRequest(_VersionedRequest):
    reason: ReopenReason
    notes: str = Field(..., max_length=NOTE_MAX)

    @field_validator("notes")
    @classmethod
    def _meaningful(cls, v: str) -> str:
        return meaningful_text(v)


class PriorityRequest(_VersionedRequest):
    priority: Priority
    notes: str = Field(..., max_length=NOTE_MAX)

    @field_validator("notes")
    @classmethod
    def _meaningful(cls, v: str) -> str:
        return meaningful_text(v)


class NoteRequest(_Request):
    content: str = Field(..., max_length=NOTE_MAX)
    referenced_note_id: str | None = Field(None, max_length=32, description="Earlier note this one corrects or follows up")

    @field_validator("content")
    @classmethod
    def _not_empty(cls, v: str) -> str:
        v = clean_text(v)
        if not v:
            raise ValueError("note content must not be empty")
        return v


# ----------------------------------------------------------------------------- responses
class AnalystOut(BaseModel):
    analyst_id: str
    display_name: str
    role: str
    simulated_identity: bool = True


class EvidenceSnapshot(BaseModel):
    """Detection evidence copied when the case was opened. Never supplied by clients."""
    risk_score: float
    risk_level: str
    behaviour_score: float | None
    graph_score: float | None
    flag_threshold: float
    cluster_id: str | None
    primary_reason: str | None
    reason_codes: list[str]
    reasons: list[dict]
    evidence_complete: bool | None = None


class DecisionOut(BaseModel):
    decision_id: str
    case_id: str
    decision_type: DecisionType
    reason_code: str | None
    reason_label: str | None
    priority: str | None
    notes: str | None
    previous_status: str
    updated_status: str
    case_version: int
    analyst: AnalystOut
    risk_score_snapshot: float
    behavioural_score_snapshot: float | None
    graph_score_snapshot: float | None
    created_at: datetime


class NoteOut(BaseModel):
    note_id: str
    case_id: str
    analyst: AnalystOut
    content: str
    referenced_note_id: str | None
    created_at: datetime


class LatestDecision(BaseModel):
    decision_id: str
    decision_type: str
    reason_code: str | None
    reason_label: str | None
    updated_status: str
    created_at: datetime


class CaseSummary(BaseModel):
    case_id: str
    simulation_id: str
    batch_id: str
    detection_run_id: str
    configuration_version: str
    account_id: str
    bank_id: str
    account_type: str
    visibility_mode: VisibilityMode
    scope_bank_id: str | None
    status: ReviewStatus
    priority: Priority | None
    initial_risk_score: float
    risk_level: str
    behaviour_score: float | None
    graph_score: float | None
    primary_reason: str | None
    reason_codes: list[str]
    cluster_id: str | None
    assigned_analyst: AnalystOut | None
    latest_decision: LatestDecision | None
    previous_case_id: str | None
    created_at: datetime
    updated_at: datetime
    reviewed_at: datetime | None
    version: int
    is_current_run: bool  # opened on the current detection batch of its simulation
    simulation_active: bool
    available_actions: list[ReviewAction]


class AccountInfo(BaseModel):
    account_id: str
    bank_id: str
    bank_name: str | None
    account_type: str
    pseudonymous_id: str | None
    available: bool  # false once the simulation's data has been pruned


class CaseDetail(CaseSummary):
    account: AccountInfo
    evidence: EvidenceSnapshot
    decisions: list[DecisionOut]
    notes: list[NoteOut]
    history: list["AuditEventOut"]
    simulation_note: str


class CasePage(BaseModel):
    items: list[CaseSummary]
    total: int
    page: int
    page_size: int
    pages: int
    simulation_id: str
    run_scope: Literal["current", "all"]
    batch_id: str | None  # current batch used when run_scope=current


class ActionResult(BaseModel):
    case: CaseSummary
    decision: DecisionOut
    audit_event_id: str
    replayed: bool  # true when an Idempotency-Key retry returned the original result


class NoteResult(BaseModel):
    note: NoteOut
    audit_event_id: str | None
    replayed: bool


class ReviewSummary(BaseModel):
    simulation_id: str
    run_scope: Literal["current", "all"]
    batch_id: str | None
    bank_id: str | None
    visibility_mode: VisibilityMode | None
    total_cases: int
    unique_accounts: int
    pending: int
    under_review: int
    dismissed: int
    escalated: int
    reopened: int
    critical_escalations: int
    high_priority_escalations: int
    reviewed_cases: int  # currently DISMISSED or ESCALATED
    completion_percentage: float | None  # reviewed / total; null when there are no cases
    by_visibility_mode: dict[str, int]
    by_priority: dict[str, int]
    note: str


class AccountReview(BaseModel):
    account_id: str
    simulation_id: str
    visibility_mode: VisibilityMode
    scope_bank_id: str | None
    detection_run_id: str | None
    flagged: bool | None
    case: CaseSummary | None
    message: str
    history: list[CaseSummary]  # every case for this account in the simulation, newest first


class ReasonOption(BaseModel):
    code: str
    label: str
    notes_required: bool


class ReasonCatalogue(BaseModel):
    dismissal: list[ReasonOption]
    escalation: list[ReasonOption]
    reopen: list[ReasonOption]
    priorities: list[ReasonOption]
    statuses: list[str]
    transitions: dict[str, list[str]]
    note_max_length: int
    meaningful_notes_min_length: int
    analyst: AnalystOut


class ReviewLink(BaseModel):
    """Compact review state attached to detection responses (investigation page)."""
    case_id: str
    status: ReviewStatus
    priority: Priority | None
    assigned_analyst_id: str | None
    latest_decision: LatestDecision | None
    reviewed_at: datetime | None
    version: int
    available_actions: list[ReviewAction]


from app.schemas.audit import AuditEventOut  # noqa: E402  (forward reference)

CaseDetail.model_rebuild()
