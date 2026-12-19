"""Human review cases (Phase 5).

Cases are opened automatically for accounts at or above the operational threshold in each
completed detection run (shared view and every single-bank view). A case keeps a copy of
the detection evidence it was opened on, so later decisions never depend on client input
and history survives when old simulations and detection runs are pruned.

Every state change is one transaction: a version-checked UPDATE of the case, an
append-only decision row and an audit event, committed together or not at all. Ground
truth, stored scores and detection runs are never written here.
"""

import hashlib
import json
import logging
import math
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.identity import SYSTEM_ANALYST, Analyst, configured_analyst
from app.database.models import (
    Account,
    AccountReason,
    AccountRiskScore,
    Analyst as AnalystRow,
    AuditEvent,
    Bank,
    DetectionBatch,
    DetectionRun,
    InvestigationNote,
    ReviewCase,
    ReviewDecision,
    Simulation,
)
from app.schemas.review import (
    DISMISS_REASONS,
    ESCALATION_REASONS,
    MEANINGFUL_MIN,
    NOTE_MAX,
    PRIORITY_LABELS,
    REOPEN_REASONS,
    AccountInfo,
    AccountReview,
    ActionResult,
    AnalystOut,
    CaseDetail,
    CasePage,
    CaseSummary,
    DecisionOut,
    EvidenceSnapshot,
    LatestDecision,
    NoteOut,
    NoteRequest,
    NoteResult,
    ReasonCatalogue,
    ReasonOption,
    ReviewLink,
    ReviewSummary,
)
from app.services import audit_service
from app.services.audit_service import as_utc, to_naive_utc, utcnow

logger = logging.getLogger("fin06.review")

STATUSES = ("PENDING", "UNDER_REVIEW", "DISMISSED", "ESCALATED", "REOPENED")
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "PENDING": ("UNDER_REVIEW", "DISMISSED", "ESCALATED"),
    "UNDER_REVIEW": ("DISMISSED", "ESCALATED"),
    "DISMISSED": ("REOPENED",),
    "ESCALATED": ("REOPENED",),
    "REOPENED": ("UNDER_REVIEW", "DISMISSED", "ESCALATED"),
}
TARGET = {"start": "UNDER_REVIEW", "dismiss": "DISMISSED", "escalate": "ESCALATED", "reopen": "REOPENED"}
ACTION_FOR_TARGET = {v: k for k, v in TARGET.items()}
DECISION_TYPE = {"start": "START_REVIEW", "dismiss": "DISMISS", "escalate": "ESCALATE", "reopen": "REOPEN",
                 "change_priority": "PRIORITY_CHANGE"}
EVENT_TYPE = {"start": "REVIEW_STARTED", "dismiss": "CASE_DISMISSED", "escalate": "CASE_ESCALATED",
              "reopen": "CASE_REOPENED", "change_priority": "PRIORITY_CHANGED"}
REASON_LABELS = {"dismiss": DISMISS_REASONS, "escalate": ESCALATION_REASONS, "reopen": REOPEN_REASONS}
ALL_REASON_LABELS = {**DISMISS_REASONS, **ESCALATION_REASONS, **REOPEN_REASONS}
RISK_SORTS = {
    "risk_desc": (ReviewCase.initial_risk_score.desc(), ReviewCase.id),
    "risk_asc": (ReviewCase.initial_risk_score.asc(), ReviewCase.id),
    "created_desc": (ReviewCase.id.desc(),),
    "created_asc": (ReviewCase.id.asc(),),
    "updated_desc": (ReviewCase.updated_at.desc(), ReviewCase.id.desc()),
    "case_id": (ReviewCase.id.asc(),),
}


# ------------------------------------------------------------------------------ identity
def seed_analysts(db: Session) -> None:
    """Insert or refresh the configured analyst and the SYSTEM actor."""
    for analyst in (configured_analyst(), SYSTEM_ANALYST):
        row = db.get(AnalystRow, analyst.analyst_id)
        if row is None:
            db.add(AnalystRow(analyst_id=analyst.analyst_id, display_name=analyst.display_name, role=analyst.role,
                              is_system=analyst.is_system, created_at=utcnow()))
        else:
            row.display_name, row.role, row.is_system = analyst.display_name, analyst.role, analyst.is_system
    db.commit()


def _analysts(db: Session) -> dict[str, AnalystOut]:
    return {a.analyst_id: AnalystOut(analyst_id=a.analyst_id, display_name=a.display_name, role=a.role)
            for a in db.scalars(select(AnalystRow)).all()}


def analyst_out(analyst: Analyst) -> AnalystOut:
    return AnalystOut(analyst_id=analyst.analyst_id, display_name=analyst.display_name, role=analyst.role)


# --------------------------------------------------------------------------- case opening
def _active_simulation_id(db: Session) -> str | None:
    return db.scalar(select(Simulation.simulation_id).where(Simulation.is_active.is_(True)))


def _current_batch_id(db: Session, simulation_id: str) -> str | None:
    return db.scalar(select(DetectionBatch.batch_id).where(
        DetectionBatch.simulation_id == simulation_id, DetectionBatch.is_current.is_(True)))


def _reason_snapshot(db: Session, run_id: str, account_ids: list[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for start in range(0, len(account_ids), 500):
        rows = db.scalars(
            select(AccountReason)
            .where(AccountReason.run_id == run_id, AccountReason.account_id.in_(account_ids[start:start + 500]))
            .order_by(AccountReason.account_id, AccountReason.contribution.desc(), AccountReason.reason_code)
        ).all()
        for r in rows:
            out.setdefault(r.account_id, []).append({
                "code": r.reason_code, "title": r.title, "severity": r.severity, "source": r.source_engine,
                "contribution": r.contribution, "is_primary": r.is_primary, "description": r.description,
            })
    return out


def create_cases_for_batch(db: Session, batch_id: str, threshold: float | None = None) -> int:
    """Open a PENDING case for every flagged account in each completed run of the batch.
    Idempotent: (detection_run_id, account_id) is unique and existing cases are skipped."""
    batch = db.get(DetectionBatch, batch_id)
    if batch is None or batch.status != "completed":
        return 0
    threshold = get_settings().detection_threshold if threshold is None else threshold
    for attempt in (1, 2):
        try:
            created = _create_cases(db, batch, threshold)
            db.commit()
            if created:
                logger.info("Opened %d review case(s) for detection batch %s", created, batch_id)
            return created
        except IntegrityError:  # another process opened the same cases first
            db.rollback()
            if attempt == 2:
                raise
    return 0


def _create_cases(db: Session, batch: DetectionBatch, threshold: float) -> int:
    runs = db.scalars(select(DetectionRun).where(DetectionRun.batch_id == batch.batch_id,
                                                 DetectionRun.status == "completed")
                      .order_by(DetectionRun.visibility_mode, DetectionRun.bank_id)).all()
    next_id = (db.scalar(select(func.max(ReviewCase.id))) or 0) + 1
    now = utcnow()
    created = 0
    for run in runs:
        existing = set(db.scalars(select(ReviewCase.account_id).where(ReviewCase.detection_run_id == run.run_id)).all())
        rows = [r for r in db.scalars(
            select(AccountRiskScore).where(AccountRiskScore.run_id == run.run_id,
                                           AccountRiskScore.combined_score >= threshold)
            .order_by(AccountRiskScore.combined_score.desc(), AccountRiskScore.account_id)).all()
            if r.account_id not in existing]
        if not rows:
            continue
        reasons = _reason_snapshot(db, run.run_id, [r.account_id for r in rows])
        for row in rows:
            previous = db.scalar(
                select(ReviewCase.case_id).where(
                    ReviewCase.simulation_id == run.simulation_id, ReviewCase.account_id == row.account_id,
                    ReviewCase.visibility_mode == run.visibility_mode,
                    ReviewCase.scope_bank_id.is_(None) if run.bank_id is None else ReviewCase.scope_bank_id == run.bank_id,
                    ReviewCase.batch_id != batch.batch_id,
                ).order_by(ReviewCase.id.desc()).limit(1))
            account_reasons = reasons.get(row.account_id, [])
            case = ReviewCase(
                id=next_id, case_id=f"CASE-{next_id:06d}", simulation_id=run.simulation_id, batch_id=batch.batch_id,
                detection_run_id=run.run_id, configuration_version=run.configuration_version,
                analysis_timestamp=run.analysis_timestamp, account_id=row.account_id, bank_id=row.bank_id,
                account_type=row.account_type, visibility_mode=run.visibility_mode, scope_bank_id=run.bank_id,
                status="PENDING", priority=None, flag_threshold=threshold, initial_risk_score=row.combined_score,
                risk_level=row.risk_level, behaviour_score=row.behaviour_score, graph_score=row.graph_score,
                cluster_id=row.cluster_id, primary_reason=row.primary_reason,
                reason_codes=[r["code"] for r in account_reasons],
                evidence_snapshot={"reasons": account_reasons, "evidence_complete": row.evidence_complete,
                                   "anomaly_score": row.anomaly_score},
                assigned_analyst_id=None, previous_case_id=previous, created_at=now, updated_at=now, version=1,
            )
            db.add(case)
            db.flush()
            audit_service.record(db, "CASE_CREATED", SYSTEM_ANALYST, case, updated_status="PENDING", created_at=now,
                                 metadata={"trigger": "detection_completed", "flag_threshold": threshold,
                                           "previous_case_id": previous})
            next_id += 1
            created += 1
    return created


def sync_active_simulation(db: Session) -> int:
    """Open any missing cases for the active simulation's current batch (startup safety net)."""
    simulation_id = _active_simulation_id(db)
    batch_id = _current_batch_id(db, simulation_id) if simulation_id else None
    return create_cases_for_batch(db, batch_id) if batch_id else 0


# ------------------------------------------------------------------------- serialisation
@dataclass
class _Context:
    active_simulation_id: str | None
    current_batches: dict[str, str | None]
    analysts: dict[str, AnalystOut]

    def current_batch(self, db: Session, simulation_id: str) -> str | None:
        if simulation_id not in self.current_batches:
            self.current_batches[simulation_id] = _current_batch_id(db, simulation_id)
        return self.current_batches[simulation_id]


def _context(db: Session) -> _Context:
    return _Context(_active_simulation_id(db), {}, _analysts(db))


def available_actions(status: str, simulation_active: bool) -> list[str]:
    if not simulation_active:
        return []
    actions = [ACTION_FOR_TARGET[t] for t in TRANSITIONS[status]]
    if status == "ESCALATED":
        actions.append("change_priority")
    return actions + ["add_note"]


def _latest(decision: ReviewDecision | None) -> LatestDecision | None:
    if decision is None:
        return None
    return LatestDecision(decision_id=decision.decision_id, decision_type=decision.decision_type,
                          reason_code=decision.reason_code, reason_label=ALL_REASON_LABELS.get(decision.reason_code or ""),
                          updated_status=decision.updated_status, created_at=as_utc(decision.created_at))


def _latest_decisions(db: Session, case_ids: list[str]) -> dict[str, ReviewDecision]:
    latest: dict[str, ReviewDecision] = {}
    if not case_ids:
        return latest
    rows = db.scalars(select(ReviewDecision).where(ReviewDecision.case_id.in_(case_ids))
                      .order_by(ReviewDecision.created_at, ReviewDecision.case_version)).all()
    for d in rows:
        latest[d.case_id] = d
    return latest


def _summary(db: Session, case: ReviewCase, ctx: _Context, latest: ReviewDecision | None) -> CaseSummary:
    active = case.simulation_id == ctx.active_simulation_id
    return CaseSummary(
        case_id=case.case_id, simulation_id=case.simulation_id, batch_id=case.batch_id,
        detection_run_id=case.detection_run_id, configuration_version=case.configuration_version,
        account_id=case.account_id, bank_id=case.bank_id, account_type=case.account_type,
        visibility_mode=case.visibility_mode, scope_bank_id=case.scope_bank_id, status=case.status,
        priority=case.priority, initial_risk_score=case.initial_risk_score, risk_level=case.risk_level,
        behaviour_score=case.behaviour_score, graph_score=case.graph_score, primary_reason=case.primary_reason,
        reason_codes=list(case.reason_codes), cluster_id=case.cluster_id,
        assigned_analyst=ctx.analysts.get(case.assigned_analyst_id) if case.assigned_analyst_id else None,
        latest_decision=_latest(latest), previous_case_id=case.previous_case_id,
        created_at=as_utc(case.created_at), updated_at=as_utc(case.updated_at), reviewed_at=as_utc(case.reviewed_at),
        version=case.version, is_current_run=ctx.current_batch(db, case.simulation_id) == case.batch_id,
        simulation_active=active, available_actions=available_actions(case.status, active),
    )


def _summaries(db: Session, cases: list[ReviewCase], ctx: _Context | None = None) -> list[CaseSummary]:
    ctx = ctx or _context(db)
    latest = _latest_decisions(db, [c.case_id for c in cases])
    return [_summary(db, c, ctx, latest.get(c.case_id)) for c in cases]


def _decision_out(d: ReviewDecision, analysts: dict[str, AnalystOut]) -> DecisionOut:
    return DecisionOut(
        decision_id=d.decision_id, case_id=d.case_id, decision_type=d.decision_type, reason_code=d.reason_code,
        reason_label=ALL_REASON_LABELS.get(d.reason_code or ""), priority=d.priority, notes=d.notes,
        previous_status=d.previous_status, updated_status=d.updated_status, case_version=d.case_version,
        analyst=analysts[d.analyst_id], risk_score_snapshot=d.risk_score_snapshot,
        behavioural_score_snapshot=d.behavioural_score_snapshot, graph_score_snapshot=d.graph_score_snapshot,
        created_at=as_utc(d.created_at),
    )


def _note_out(n: InvestigationNote, analysts: dict[str, AnalystOut]) -> NoteOut:
    return NoteOut(note_id=n.note_id, case_id=n.case_id, analyst=analysts[n.analyst_id], content=n.content,
                   referenced_note_id=n.referenced_note_id, created_at=as_utc(n.created_at))


def _evidence(case: ReviewCase) -> EvidenceSnapshot:
    snap = case.evidence_snapshot or {}
    return EvidenceSnapshot(
        risk_score=case.initial_risk_score, risk_level=case.risk_level, behaviour_score=case.behaviour_score,
        graph_score=case.graph_score, flag_threshold=case.flag_threshold, cluster_id=case.cluster_id,
        primary_reason=case.primary_reason, reason_codes=list(case.reason_codes), reasons=snap.get("reasons", []),
        evidence_complete=snap.get("evidence_complete"),
    )


# -------------------------------------------------------------------------------- queries
def load_case(db: Session, case_id: str) -> ReviewCase:
    case = db.scalar(select(ReviewCase).where(ReviewCase.case_id == case_id))
    if case is None:
        raise AppError(404, "case_not_found", f"Review case {case_id!r} not found")
    return case


def resolve_simulation(db: Session, simulation_id: str | None) -> str:
    """The simulation to read: the one asked for (it may be historical) or the active one."""
    if simulation_id:
        known = db.scalar(select(func.count()).select_from(ReviewCase).where(ReviewCase.simulation_id == simulation_id))
        if not known and db.get(Simulation, simulation_id) is None:
            raise AppError(404, "simulation_not_found", f"No simulation or review history for {simulation_id!r}")
        return simulation_id
    active = _active_simulation_id(db)
    if active is None:
        raise AppError(503, "no_active_simulation", "No active simulation. Generate one first.")
    return active


@dataclass
class CaseFilters:
    simulation_id: str | None = None
    run_scope: str = "current"
    detection_run_id: str | None = None
    account_id: str | None = None
    bank_id: str | None = None
    status: str | None = None
    risk_level: str | None = None
    priority: str | None = None
    visibility_mode: str | None = None
    analyst_id: str | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None


def _case_conditions(db: Session, f: CaseFilters) -> tuple[list, str, str | None, str]:
    simulation_id = resolve_simulation(db, f.simulation_id)
    batch_id = _current_batch_id(db, simulation_id) if f.run_scope == "current" and not f.detection_run_id else None
    scope = "current" if batch_id else "all"
    created_from, created_to = to_naive_utc(f.created_from), to_naive_utc(f.created_to)
    if created_from and created_to and created_from > created_to:
        raise AppError(422, "invalid_date_range", "created_from must not be after created_to")
    conditions = [ReviewCase.simulation_id == simulation_id]
    if batch_id:
        conditions.append(ReviewCase.batch_id == batch_id)
    for column, value in ((ReviewCase.detection_run_id, f.detection_run_id), (ReviewCase.account_id, f.account_id),
                          (ReviewCase.bank_id, f.bank_id), (ReviewCase.status, f.status),
                          (ReviewCase.risk_level, f.risk_level), (ReviewCase.priority, f.priority),
                          (ReviewCase.visibility_mode, f.visibility_mode),
                          (ReviewCase.assigned_analyst_id, f.analyst_id)):
        if value is not None:
            conditions.append(column == value)
    if created_from:
        conditions.append(ReviewCase.created_at >= created_from)
    if created_to:
        conditions.append(ReviewCase.created_at <= created_to)
    return conditions, simulation_id, batch_id, scope


def list_cases(db: Session, f: CaseFilters, sort: str, page: int, page_size: int) -> CasePage:
    conditions, simulation_id, batch_id, scope = _case_conditions(db, f)
    total = db.scalar(select(func.count()).select_from(ReviewCase).where(*conditions)) or 0
    cases = db.scalars(select(ReviewCase).where(*conditions).order_by(*RISK_SORTS[sort])
                       .offset((page - 1) * page_size).limit(page_size)).all()
    return CasePage(items=_summaries(db, list(cases)), total=total, page=page, page_size=page_size,
                    pages=math.ceil(total / page_size) if total else 0, simulation_id=simulation_id,
                    run_scope=scope, batch_id=batch_id)


def summary(db: Session, f: CaseFilters) -> ReviewSummary:
    conditions, simulation_id, batch_id, scope = _case_conditions(db, f)
    by_status = dict(db.execute(select(ReviewCase.status, func.count()).where(*conditions)
                                .group_by(ReviewCase.status)).all())
    by_mode = dict(db.execute(select(ReviewCase.visibility_mode, func.count()).where(*conditions)
                              .group_by(ReviewCase.visibility_mode)).all())
    by_priority = dict(db.execute(select(ReviewCase.priority, func.count())
                                  .where(*conditions, ReviewCase.status == "ESCALATED")
                                  .group_by(ReviewCase.priority)).all())
    unique_accounts = db.scalar(select(func.count(func.distinct(ReviewCase.account_id))).where(*conditions)) or 0
    total = sum(by_status.values())
    reviewed = by_status.get("DISMISSED", 0) + by_status.get("ESCALATED", 0)
    return ReviewSummary(
        simulation_id=simulation_id, run_scope=scope, batch_id=batch_id, bank_id=f.bank_id,
        visibility_mode=f.visibility_mode, total_cases=total, unique_accounts=unique_accounts,
        pending=by_status.get("PENDING", 0), under_review=by_status.get("UNDER_REVIEW", 0),
        dismissed=by_status.get("DISMISSED", 0), escalated=by_status.get("ESCALATED", 0),
        reopened=by_status.get("REOPENED", 0), critical_escalations=by_priority.get("CRITICAL", 0),
        high_priority_escalations=by_priority.get("HIGH", 0), reviewed_cases=reviewed,
        completion_percentage=round(reviewed / total * 100, 2) if total else None,
        by_visibility_mode={m: by_mode.get(m, 0) for m in ("shared", "single_bank")},
        by_priority={p: by_priority.get(p, 0) for p in PRIORITY_LABELS},
        note="Counts are current case statuses. A case is reviewed when it is DISMISSED or ESCALATED; "
             "REOPENED cases count as open again. An account flagged in the shared view and in its own "
             "bank's view has one case per view (see unique_accounts).",
    )


def case_detail(db: Session, case_id: str) -> CaseDetail:
    case = load_case(db, case_id)
    ctx = _context(db)
    decisions = db.scalars(select(ReviewDecision).where(ReviewDecision.case_id == case_id)
                           .order_by(ReviewDecision.created_at, ReviewDecision.case_version)).all()
    notes = db.scalars(select(InvestigationNote).where(InvestigationNote.case_id == case_id)
                       .order_by(InvestigationNote.created_at, InvestigationNote.note_id)).all()
    account = db.get(Account, (case.simulation_id, case.account_id))
    bank = db.get(Bank, (case.simulation_id, case.bank_id))
    base = _summary(db, case, ctx, decisions[-1] if decisions else None)
    simulation_note = ("Simulation-only case: decisions record an analyst's judgement and never restrict accounts, "
                       "contact banks or change detection scores or synthetic labels.")
    if not base.simulation_active:
        simulation_note += " This case belongs to an inactive simulation and is read-only."
    elif not base.is_current_run:
        simulation_note += " A newer detection run exists for this simulation; this case keeps its original evidence."
    return CaseDetail(
        **base.model_dump(),
        account=AccountInfo(account_id=case.account_id, bank_id=case.bank_id, bank_name=bank.bank_name if bank else None,
                            account_type=case.account_type, pseudonymous_id=account.pseudonymous_id if account else None,
                            available=account is not None),
        evidence=_evidence(case),
        decisions=[_decision_out(d, ctx.analysts) for d in decisions],
        notes=[_note_out(n, ctx.analysts) for n in notes],
        history=audit_service.case_history(db, case_id),
        simulation_note=simulation_note,
    )


def notes_for(db: Session, case_id: str) -> list[NoteOut]:
    load_case(db, case_id)
    analysts = _analysts(db)
    notes = db.scalars(select(InvestigationNote).where(InvestigationNote.case_id == case_id)
                       .order_by(InvestigationNote.created_at, InvestigationNote.note_id)).all()
    return [_note_out(n, analysts) for n in notes]


def account_review(db: Session, account_id: str, simulation_id: str | None, visibility_mode: str,
                   bank_id: str | None, detection_run_id: str | None) -> AccountReview:
    """Read-only: never opens a case."""
    simulation_id = resolve_simulation(db, simulation_id)
    ctx = _context(db)
    history_cases = db.scalars(select(ReviewCase).where(ReviewCase.simulation_id == simulation_id,
                                                        ReviewCase.account_id == account_id)
                               .order_by(ReviewCase.id.desc())).all()
    account_exists = db.get(Account, (simulation_id, account_id)) is not None
    if not history_cases and not account_exists:
        raise AppError(404, "account_not_found", f"Account {account_id!r} not found in simulation {simulation_id}")
    history = _summaries(db, list(history_cases), ctx)
    scope_bank = bank_id if visibility_mode == "single_bank" else None
    if visibility_mode == "single_bank" and not bank_id:
        raise AppError(422, "bank_id_required", "visibility_mode=single_bank needs bank_id")

    run_id, flagged, case = detection_run_id, None, None
    if run_id is None and simulation_id == ctx.active_simulation_id:
        batch_id = ctx.current_batch(db, simulation_id)
        if batch_id is None:
            raise AppError(409, "detection_not_available", "Detection results are not available yet for this simulation.")
        key = "shared" if visibility_mode == "shared" else f"bank:{bank_id}"
        run_id = db.scalar(select(DetectionRun.run_id).where(DetectionRun.batch_id == batch_id, DetectionRun.scope_key == key))
        if run_id is None:
            raise AppError(404, "bank_not_found", f"No detection scope for bank {bank_id!r}")
    if run_id is not None:
        case = next((c for c in history if c.detection_run_id == run_id), None)
        score = db.get(AccountRiskScore, (run_id, account_id))
        if score is not None:
            flagged = score.combined_score >= get_settings().detection_threshold
        elif case is None and simulation_id == ctx.active_simulation_id:
            raise AppError(404, "account_not_scored", f"Account {account_id!r} is not scored in this detection scope.")
    else:  # historical simulation without a run: latest case in the requested view
        case = next((c for c in history if c.visibility_mode == visibility_mode and c.scope_bank_id == scope_bank), None)
        run_id = case.detection_run_id if case else None
    if case is not None:
        message = f"Review case {case.case_id} is {case.status}."
    elif flagged is False:
        message = "The account is below the flag threshold in this detection run, so no review case exists."
    else:
        message = "No review case exists for this account in this detection context."
    return AccountReview(account_id=account_id, simulation_id=simulation_id, visibility_mode=visibility_mode,
                         scope_bank_id=scope_bank, detection_run_id=run_id, flagged=flagged, case=case,
                         message=message, history=history)


def reason_catalogue() -> ReasonCatalogue:
    def options(labels: dict[str, str], always: bool = False) -> list[ReasonOption]:
        return [ReasonOption(code=c, label=label, notes_required=always or c == "OTHER") for c, label in labels.items()]

    return ReasonCatalogue(
        dismissal=options(DISMISS_REASONS), escalation=options(ESCALATION_REASONS, True),
        reopen=options(REOPEN_REASONS, True),
        priorities=[ReasonOption(code=p, label=label, notes_required=False) for p, label in PRIORITY_LABELS.items()],
        statuses=list(STATUSES), transitions={k: list(v) for k, v in TRANSITIONS.items()},
        note_max_length=NOTE_MAX, meaningful_notes_min_length=MEANINGFUL_MIN, analyst=analyst_out(configured_analyst()),
    )


# ------------------------------------------------------------------------- integration
def review_link(db: Session, run_id: str, account_id: str) -> ReviewLink | None:
    case = db.scalar(select(ReviewCase).where(ReviewCase.detection_run_id == run_id, ReviewCase.account_id == account_id))
    if case is None:
        return None
    s = _summaries(db, [case])[0]
    return ReviewLink(case_id=s.case_id, status=s.status, priority=s.priority,
                      assigned_analyst_id=case.assigned_analyst_id, latest_decision=s.latest_decision,
                      reviewed_at=s.reviewed_at, version=s.version, available_actions=s.available_actions)


def statuses_for_run(db: Session, run_id: str) -> dict[str, tuple[str, str]]:
    return {a: (c, s) for a, c, s in db.execute(
        select(ReviewCase.account_id, ReviewCase.case_id, ReviewCase.status).where(ReviewCase.detection_run_id == run_id)).all()}


def overview_fields(db: Session, simulation_id: str) -> dict:
    batch_id = _current_batch_id(db, simulation_id)
    if batch_id is None:
        return {"review": None}
    s = summary(db, CaseFilters(simulation_id=simulation_id, run_scope="current"))
    return {"review": {"batch_id": batch_id, "total_cases": s.total_cases, "pending": s.pending,
                       "under_review": s.under_review, "dismissed": s.dismissed, "escalated": s.escalated,
                       "reopened": s.reopened, "critical_escalations": s.critical_escalations,
                       "completion_percentage": s.completion_percentage}}


# ------------------------------------------------------------------------------- actions
def _hash(action: str, payload: dict) -> str:
    return hashlib.sha256(json.dumps({"action": action, **payload}, sort_keys=True, default=str).encode()).hexdigest()


def _event_for(db: Session, *, decision_id: str | None = None, note_id: str | None = None) -> str | None:
    column, value = (AuditEvent.decision_id, decision_id) if decision_id else (AuditEvent.note_id, note_id)
    return db.scalar(select(AuditEvent.event_id).where(column == value).order_by(AuditEvent.sequence).limit(1))


def _replay_decision(db: Session, case: ReviewCase, key: str | None, request_hash: str) -> ActionResult | None:
    if not key:
        return None
    d = db.scalar(select(ReviewDecision).where(ReviewDecision.case_id == case.case_id, ReviewDecision.idempotency_key == key))
    if d is None:
        return None
    if d.request_hash != request_hash:
        raise AppError(409, "idempotency_key_reused",
                       "This Idempotency-Key was already used for a different request on this case.",
                       {"decision_id": d.decision_id})
    ctx = _context(db)
    db.refresh(case)
    return ActionResult(case=_summaries(db, [case], ctx)[0], decision=_decision_out(d, ctx.analysts),
                        audit_event_id=_event_for(db, decision_id=d.decision_id), replayed=True)


def _require_active(db: Session, case: ReviewCase) -> None:
    if case.simulation_id != _active_simulation_id(db):
        raise AppError(409, "simulation_inactive",
                       f"Case {case.case_id} belongs to simulation {case.simulation_id}, which is no longer active. "
                       "Historical cases are read-only.", {"simulation_id": case.simulation_id})


def perform_action(db: Session, case_id: str, action: str, body, analyst: Analyst, idempotency_key: str | None) -> ActionResult:
    """start / dismiss / escalate / reopen / change_priority, as one transaction."""
    try:
        case = load_case(db, case_id)
        payload = body.model_dump()
        request_hash = _hash(action, payload)
        replay = _replay_decision(db, case, idempotency_key, request_hash)
        if replay:
            return replay
        _require_active(db, case)
        if body.expected_version != case.version:
            raise AppError(409, "stale_version",
                           f"Case {case_id} changed since it was loaded (version {case.version}, expected "
                           f"{body.expected_version}). Reload the case and try again.",
                           {"current_version": case.version, "expected_version": body.expected_version,
                            "current_status": case.status})
        previous_status, previous_priority = case.status, case.priority
        if action == "change_priority":
            if case.status != "ESCALATED":
                raise AppError(409, "invalid_transition", "Priority can only be changed on an ESCALATED case.",
                               {"current_status": case.status})
            if body.priority == case.priority:
                raise AppError(409, "priority_unchanged", f"Case {case_id} already has priority {case.priority}.")
            new_status = case.status
        else:
            new_status = TARGET[action]
            if new_status not in TRANSITIONS[case.status]:
                raise AppError(409, "invalid_transition", f"Cannot move case {case_id} from {case.status} to {new_status}.",
                               {"current_status": case.status, "requested_status": new_status,
                                "allowed_statuses": list(TRANSITIONS[case.status])})

        now = utcnow()
        values: dict = {"status": new_status, "version": case.version + 1, "updated_at": now,
                        "assigned_analyst_id": analyst.analyst_id}
        reason = getattr(body, "reason", None)
        priority = getattr(body, "priority", None)
        notes = getattr(body, "notes", None)
        if action in ("dismiss", "escalate"):
            values["reviewed_at"] = now
        if action == "dismiss":
            values["priority"] = None
        if action in ("escalate", "change_priority"):
            values["priority"] = priority
        result = db.execute(update(ReviewCase).where(ReviewCase.case_id == case_id, ReviewCase.version == body.expected_version)
                            .values(**values))
        if result.rowcount != 1:
            raise AppError(409, "stale_version", f"Case {case_id} was changed by another request. Reload and try again.")
        db.refresh(case)

        decision = ReviewDecision(
            decision_id="DEC-" + uuid.uuid4().hex[:20].upper(), case_id=case_id, analyst_id=analyst.analyst_id,
            decision_type=DECISION_TYPE[action], reason_code=reason, priority=case.priority, notes=notes,
            previous_status=previous_status, updated_status=new_status, case_version=case.version,
            risk_score_snapshot=case.initial_risk_score, behavioural_score_snapshot=case.behaviour_score,
            graph_score_snapshot=case.graph_score, evidence_snapshot=_evidence(case).model_dump(),
            idempotency_key=idempotency_key, request_hash=request_hash, created_at=now,
        )
        db.add(decision)
        db.flush()
        event = audit_service.record(
            db, EVENT_TYPE[action], analyst, case, previous_status=previous_status, updated_status=new_status,
            priority=case.priority, reason_code=reason, notes=notes, decision_id=decision.decision_id, created_at=now,
            metadata={"reason_label": REASON_LABELS.get(action, {}).get(reason) if reason else None,
                      "previous_priority": previous_priority, "case_version": case.version,
                      "idempotency_key": idempotency_key, "simulation_only": True},
        )
        db.flush()
        db.commit()
    except OperationalError as exc:  # e.g. SQLite busy: another writer holds the case
        db.rollback()
        raise AppError(409, "concurrent_update", "The case is being changed by another request. Reload and try again.") from exc
    except IntegrityError:
        db.rollback()  # a concurrent retry with the same key won the race: return its result
        case = load_case(db, case_id)
        replay = _replay_decision(db, case, idempotency_key, _hash(action, body.model_dump()))
        if replay:
            return replay
        raise AppError(409, "conflict", "The case was changed concurrently. Reload and try again.") from None
    except Exception:
        db.rollback()
        raise
    ctx = _context(db)
    return ActionResult(case=_summaries(db, [case], ctx)[0], decision=_decision_out(decision, ctx.analysts),
                        audit_event_id=event.event_id, replayed=False)


def add_note(db: Session, case_id: str, body: NoteRequest, analyst: Analyst, idempotency_key: str | None) -> NoteResult:
    try:
        case = load_case(db, case_id)
        request_hash = _hash("add_note", body.model_dump())
        if idempotency_key:
            existing = db.scalar(select(InvestigationNote).where(InvestigationNote.case_id == case_id,
                                                                 InvestigationNote.idempotency_key == idempotency_key))
            if existing is not None:
                if existing.request_hash != request_hash:
                    raise AppError(409, "idempotency_key_reused",
                                   "This Idempotency-Key was already used for a different note on this case.")
                return NoteResult(note=_note_out(existing, _analysts(db)),
                                  audit_event_id=_event_for(db, note_id=existing.note_id), replayed=True)
        _require_active(db, case)
        if body.referenced_note_id:
            ref = db.get(InvestigationNote, body.referenced_note_id)
            if ref is None or ref.case_id != case_id:
                raise AppError(404, "note_not_found",
                               f"Note {body.referenced_note_id!r} does not exist on case {case_id}.")
        now = utcnow()
        note = InvestigationNote(note_id="NOTE-" + uuid.uuid4().hex[:20].upper(), case_id=case_id,
                                 analyst_id=analyst.analyst_id, content=body.content,
                                 referenced_note_id=body.referenced_note_id, idempotency_key=idempotency_key,
                                 request_hash=request_hash, created_at=now)
        db.add(note)
        db.flush()
        event = audit_service.record(db, "NOTE_ADDED", analyst, case, previous_status=case.status,
                                     updated_status=case.status, priority=case.priority, notes=body.content,
                                     note_id=note.note_id, created_at=now,
                                     metadata={"referenced_note_id": body.referenced_note_id,
                                               "idempotency_key": idempotency_key})
        db.flush()
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "conflict", "The note conflicts with a concurrent request. Reload and try again.") from None
    except Exception:
        db.rollback()
        raise
    return NoteResult(note=_note_out(note, _analysts(db)), audit_event_id=event.event_id, replayed=False)
