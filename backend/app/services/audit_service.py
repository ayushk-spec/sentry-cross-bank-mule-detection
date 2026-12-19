"""Append-only audit log (Phase 5).

record() only adds an event to the caller's open transaction; the caller commits it
together with the state change it describes, so neither can exist without the other.
This module has no update or delete function, and no route can change an event.
"""

import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import and_, distinct, func, select, true
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.identity import Analyst
from app.database.models import AuditEvent, ReviewCase
from app.schemas.audit import AuditEventOut, AuditPage, AuditSummary

EVENT_TYPES = (
    "CASE_CREATED", "REVIEW_STARTED", "CASE_DISMISSED", "CASE_ESCALATED", "CASE_REOPENED",
    "NOTE_ADDED", "PRIORITY_CHANGED", "REPORT_EXPORTED",
)
DECISION_EVENTS = ("REVIEW_STARTED", "CASE_DISMISSED", "CASE_ESCALATED", "CASE_REOPENED", "PRIORITY_CHANGED")


def utcnow() -> datetime:
    """Naive UTC, the convention of every table in this database."""
    return datetime.now(UTC).replace(tzinfo=None)


def as_utc(value: datetime | None) -> datetime | None:
    return None if value is None else value.replace(tzinfo=UTC)


def to_naive_utc(value: datetime | None) -> datetime | None:
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def record(
    db: Session,
    action_type: str,
    analyst: Analyst,
    case: ReviewCase | None = None,
    *,
    previous_status: str | None = None,
    updated_status: str | None = None,
    priority: str | None = None,
    reason_code: str | None = None,
    notes: str | None = None,
    note_id: str | None = None,
    decision_id: str | None = None,
    simulation_id: str | None = None,
    account_id: str | None = None,
    metadata: dict | None = None,
    created_at: datetime | None = None,
) -> AuditEvent:
    """Add one event. Case identifiers and score snapshots come from the stored case,
    never from the request."""
    if action_type not in EVENT_TYPES:
        raise ValueError(f"unknown audit event type {action_type!r}")
    event = AuditEvent(
        event_id="EVT-" + uuid.uuid4().hex[:20].upper(),
        action_type=action_type,
        analyst_id=analyst.analyst_id,
        analyst_name=analyst.display_name,
        analyst_role=analyst.role,
        previous_status=previous_status,
        updated_status=updated_status,
        priority=priority,
        reason_code=reason_code,
        notes=notes,
        note_id=note_id,
        decision_id=decision_id,
        metadata_json=metadata or {},
        created_at=created_at or utcnow(),
        simulation_id=simulation_id,
        account_id=account_id,
    )
    if case is not None:
        event.case_id = case.case_id
        event.simulation_id = case.simulation_id
        event.batch_id = case.batch_id
        event.detection_run_id = case.detection_run_id
        event.account_id = case.account_id
        event.bank_id = case.bank_id
        event.visibility_mode = case.visibility_mode
        event.risk_score = case.initial_risk_score
        event.behaviour_score = case.behaviour_score
        event.graph_score = case.graph_score
        event.risk_level = case.risk_level
        event.reason_codes = list(case.reason_codes)
        event.cluster_id = case.cluster_id
    db.add(event)
    return event


def to_out(event: AuditEvent) -> AuditEventOut:
    return AuditEventOut(
        event_id=event.event_id, sequence=event.sequence, action_type=event.action_type, case_id=event.case_id,
        simulation_id=event.simulation_id, batch_id=event.batch_id, detection_run_id=event.detection_run_id,
        account_id=event.account_id, bank_id=event.bank_id, visibility_mode=event.visibility_mode,
        analyst_id=event.analyst_id, analyst_name=event.analyst_name, analyst_role=event.analyst_role,
        previous_status=event.previous_status, updated_status=event.updated_status, priority=event.priority,
        reason_code=event.reason_code, notes=event.notes, note_id=event.note_id, decision_id=event.decision_id,
        risk_score=event.risk_score, behaviour_score=event.behaviour_score, graph_score=event.graph_score,
        risk_level=event.risk_level, reason_codes=event.reason_codes, cluster_id=event.cluster_id,
        metadata=event.metadata_json or {}, created_at=as_utc(event.created_at),
    )


@dataclass
class AuditFilters:
    simulation_id: str | None = None  # None with all_simulations=True means every simulation
    all_simulations: bool = False
    detection_run_id: str | None = None
    account_id: str | None = None
    case_id: str | None = None
    bank_id: str | None = None
    analyst_id: str | None = None
    event_type: str | None = None
    previous_status: str | None = None
    updated_status: str | None = None
    priority: str | None = None
    visibility_mode: str | None = None
    start: datetime | None = None
    end: datetime | None = None

    def validate(self) -> "AuditFilters":
        self.start, self.end = to_naive_utc(self.start), to_naive_utc(self.end)
        if self.start and self.end and self.start > self.end:
            raise AppError(422, "invalid_date_range", "start must not be after end",
                           {"start": self.start, "end": self.end})
        return self

    def as_dict(self) -> dict:
        return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in self.__dict__.items() if v not in (None, False)}


def _conditions(f: AuditFilters) -> list:
    conditions = []
    if not f.all_simulations and f.simulation_id:
        conditions.append(AuditEvent.simulation_id == f.simulation_id)
    for column, value in (
        (AuditEvent.detection_run_id, f.detection_run_id), (AuditEvent.account_id, f.account_id),
        (AuditEvent.case_id, f.case_id), (AuditEvent.bank_id, f.bank_id), (AuditEvent.analyst_id, f.analyst_id),
        (AuditEvent.action_type, f.event_type), (AuditEvent.previous_status, f.previous_status),
        (AuditEvent.updated_status, f.updated_status), (AuditEvent.priority, f.priority),
        (AuditEvent.visibility_mode, f.visibility_mode),
    ):
        if value is not None:
            conditions.append(column == value)
    if f.start:
        conditions.append(AuditEvent.created_at >= f.start)
    if f.end:
        conditions.append(AuditEvent.created_at <= f.end)
    return conditions


def query_events(db: Session, f: AuditFilters, *, newest_first: bool = True, limit: int | None = None, offset: int = 0) -> list[AuditEvent]:
    order = AuditEvent.sequence.desc() if newest_first else AuditEvent.sequence.asc()
    stmt = select(AuditEvent).where(and_(true(), *_conditions(f))).order_by(order).offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(db.scalars(stmt).all())


def list_events(db: Session, f: AuditFilters, page: int, page_size: int, newest_first: bool = True) -> AuditPage:
    total = db.scalar(select(func.count()).select_from(AuditEvent).where(and_(true(), *_conditions(f)))) or 0
    items = query_events(db, f, newest_first=newest_first, limit=page_size, offset=(page - 1) * page_size)
    return AuditPage(items=[to_out(e) for e in items], total=total, page=page, page_size=page_size,
                     pages=math.ceil(total / page_size) if total else 0,
                     simulation_id=None if f.all_simulations else f.simulation_id)


def get_event(db: Session, event_id: str) -> AuditEventOut:
    event = db.scalar(select(AuditEvent).where(AuditEvent.event_id == event_id))
    if event is None:
        raise AppError(404, "audit_event_not_found", f"Audit event {event_id!r} not found")
    return to_out(event)


def case_history(db: Session, case_id: str) -> list[AuditEventOut]:
    if db.scalar(select(ReviewCase.case_id).where(ReviewCase.case_id == case_id)) is None:
        raise AppError(404, "case_not_found", f"Review case {case_id!r} not found")
    return [to_out(e) for e in query_events(db, AuditFilters(case_id=case_id, all_simulations=True), newest_first=False)]


def account_history(db: Session, simulation_id: str, account_id: str) -> list[AuditEventOut]:
    f = AuditFilters(simulation_id=simulation_id, account_id=account_id)
    return [to_out(e) for e in query_events(db, f, newest_first=False)]


def summary(db: Session, f: AuditFilters, recent: int = 10) -> AuditSummary:
    where = and_(true(), *_conditions(f))
    by_type = dict(db.execute(
        select(AuditEvent.action_type, func.count()).where(where).group_by(AuditEvent.action_type)).all())

    def unique_cases(action: str | None = None) -> int:
        stmt = select(func.count(distinct(AuditEvent.case_id))).where(where, AuditEvent.case_id.is_not(None))
        if action:
            stmt = stmt.where(AuditEvent.action_type == action)
        return db.scalar(stmt) or 0

    first, last, analysts = db.execute(
        select(func.min(AuditEvent.created_at), func.max(AuditEvent.created_at),
               func.count(distinct(AuditEvent.analyst_id))).where(where)).one()
    return AuditSummary(
        simulation_id=None if f.all_simulations else f.simulation_id,
        total_events=sum(by_type.values()),
        events_by_type={t: by_type.get(t, 0) for t in EVENT_TYPES},
        total_review_decisions=sum(by_type.get(t, 0) for t in DECISION_EVENTS),
        total_dismissals=by_type.get("CASE_DISMISSED", 0),
        total_escalations=by_type.get("CASE_ESCALATED", 0),
        total_reopenings=by_type.get("CASE_REOPENED", 0),
        total_notes=by_type.get("NOTE_ADDED", 0),
        total_exports=by_type.get("REPORT_EXPORTED", 0),
        cases_with_events=unique_cases(),
        cases_ever_dismissed=unique_cases("CASE_DISMISSED"),
        cases_ever_escalated=unique_cases("CASE_ESCALATED"),
        cases_ever_reopened=unique_cases("CASE_REOPENED"),
        analysts_involved=analysts or 0,
        first_event_at=as_utc(first),
        last_event_at=as_utc(last),
        recent_activity=[to_out(e) for e in query_events(db, f, limit=recent)],
        note="total_* fields count events; cases_* fields count distinct cases. One case can be "
             "dismissed, reopened and escalated, so event totals can exceed case counts. CASE_CREATED "
             "events are written by the SYSTEM actor when detection completes.",
    )
