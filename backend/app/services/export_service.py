"""CSV export of the audit log and review decisions (Phase 5).

Files are UTF-8 with a byte-order mark so Excel detects the encoding. The csv module
quotes commas, quotes and newlines. Every text cell that a spreadsheet could treat as a
formula (it starts with = + - @, a tab or a carriage return) is prefixed with an
apostrophe. Ground truth, secrets and configuration are never exported: only columns
listed here are written.
"""

import csv
import io
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.identity import Analyst
from app.database.models import Analyst as AnalystRow, ReviewCase, ReviewDecision
from app.services import audit_service
from app.services.audit_service import AuditFilters, as_utc, utcnow

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

EVENT_COLUMNS = [
    ("Event ID", "event_id"), ("Timestamp (UTC)", "created_at"), ("Action", "action_type"), ("Case ID", "case_id"),
    ("Simulation ID", "simulation_id"), ("Detection Run ID", "detection_run_id"), ("Account ID", "account_id"),
    ("Bank", "bank_id"), ("Visibility Mode", "visibility_mode"), ("Analyst ID", "analyst_id"),
    ("Analyst", "analyst_name"), ("Previous Status", "previous_status"), ("Updated Status", "updated_status"),
    ("Priority", "priority"), ("Risk Score", "risk_score"), ("Behaviour Score", "behaviour_score"),
    ("Graph Score", "graph_score"), ("Risk Level", "risk_level"), ("Decision Reason", "reason_code"),
    ("Reason Codes", "reason_codes"), ("Cluster ID", "cluster_id"), ("Notes", "notes"), ("Note ID", "note_id"),
    ("Decision ID", "decision_id"),
]
DECISION_COLUMNS = [
    "Decision ID", "Timestamp (UTC)", "Case ID", "Simulation ID", "Detection Run ID", "Account ID", "Bank",
    "Visibility Mode", "Analyst ID", "Analyst", "Decision", "Previous Status", "Updated Status", "Priority", "Decision Reason",
    "Risk Score", "Behaviour Score", "Graph Score", "Notes",
]


def safe_cell(value) -> str:
    """Render a value for CSV and neutralise spreadsheet formulas in text."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, datetime):
        return as_utc(value).isoformat().replace("+00:00", "Z")
    if isinstance(value, (list, tuple)):
        value = ";".join(str(v) for v in value)
    text = str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


def _write(header: list[str], rows: list[list]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([safe_cell(v) for v in row])
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def filename(dataset: str, case_id: str | None = None) -> str:
    day = utcnow().date().isoformat()
    if case_id:
        return f"SENTRY_Case_{case_id}_History_{day}.csv"
    return f"SENTRY_Review_Decisions_{day}.csv" if dataset == "decisions" else f"SENTRY_Audit_Log_{day}.csv"


def export(db: Session, f: AuditFilters, dataset: str, analyst: Analyst) -> tuple[bytes, str, int]:
    """Build the CSV, then record a REPORT_EXPORTED audit event for it. Returns (content, filename, rows)."""
    if dataset == "decisions":
        content, rows = _decisions(db, f)
    else:
        events = audit_service.query_events(db, f, newest_first=False)
        content = _write([c for c, _ in EVENT_COLUMNS], [[getattr(e, attr) for _, attr in EVENT_COLUMNS] for e in events])
        rows = len(events)
    name = filename(dataset, f.case_id)
    case = db.scalar(select(ReviewCase).where(ReviewCase.case_id == f.case_id)) if f.case_id else None
    try:
        audit_service.record(db, "REPORT_EXPORTED", analyst, case,
                             simulation_id=None if f.all_simulations else f.simulation_id, account_id=f.account_id,
                             metadata={"dataset": dataset, "filename": name, "rows": rows, "filters": f.as_dict()})
        db.commit()
    except Exception:
        db.rollback()
        raise
    return content, name, rows


def _decisions(db: Session, f: AuditFilters) -> tuple[bytes, int]:
    """Review decisions joined to their case, with the same filters as the audit log."""
    stmt = select(ReviewDecision, ReviewCase).join(ReviewCase, ReviewCase.case_id == ReviewDecision.case_id)
    if not f.all_simulations and f.simulation_id:
        stmt = stmt.where(ReviewCase.simulation_id == f.simulation_id)
    for column, value in ((ReviewCase.detection_run_id, f.detection_run_id), (ReviewCase.account_id, f.account_id),
                          (ReviewCase.case_id, f.case_id), (ReviewCase.bank_id, f.bank_id),
                          (ReviewDecision.analyst_id, f.analyst_id), (ReviewDecision.previous_status, f.previous_status),
                          (ReviewDecision.updated_status, f.updated_status), (ReviewDecision.priority, f.priority),
                          (ReviewCase.visibility_mode, f.visibility_mode)):
        if value is not None:
            stmt = stmt.where(column == value)
    if f.event_type:
        decision_type = {"REVIEW_STARTED": "START_REVIEW", "CASE_DISMISSED": "DISMISS", "CASE_ESCALATED": "ESCALATE",
                         "CASE_REOPENED": "REOPEN", "PRIORITY_CHANGED": "PRIORITY_CHANGE"}.get(f.event_type)
        stmt = stmt.where(ReviewDecision.decision_type == (decision_type or "__none__"))
    if f.start:
        stmt = stmt.where(ReviewDecision.created_at >= f.start)
    if f.end:
        stmt = stmt.where(ReviewDecision.created_at <= f.end)
    names = dict(db.execute(select(AnalystRow.analyst_id, AnalystRow.display_name)).all())
    rows = [[d.decision_id, d.created_at, c.case_id, c.simulation_id, c.detection_run_id, c.account_id, c.bank_id,
             c.visibility_mode, d.analyst_id, names.get(d.analyst_id), d.decision_type, d.previous_status, d.updated_status, d.priority,
             d.reason_code, d.risk_score_snapshot, d.behavioural_score_snapshot, d.graph_score_snapshot, d.notes]
            for d, c in db.execute(stmt.order_by(ReviewDecision.created_at, ReviewDecision.case_version)).all()]
    return _write(DECISION_COLUMNS, rows), len(rows)
