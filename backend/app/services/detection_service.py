"""Detection orchestration.

A batch analyses the active simulation in every visibility scope: the shared view, then
each bank on its own (6 scopes for 5 banks). The same engines, configuration and
analysis time are used everywhere; only the visible transactions differ.

Execution: one background worker thread (single-instance demo). Each job opens its own
database session. A batch becomes the current result only after all scopes succeed, in
one transaction that also retires the previous result, so readers never see a mix.
"""

import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime

import numpy as np
import pandas as pd
from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.connection import SessionLocal
from app.database.models import (
    AccountReason,
    AccountRiskScore,
    Bank,
    BehaviouralFingerprint,
    ClusterMember,
    DetectedCluster,
    DetectionBatch,
    DetectionRun,
    Simulation,
)
from app.engines.behaviour_engine import BehaviourEngine
from app.engines.detection_config import DEFAULT_CONFIG, DetectionConfig
from app.engines.feature_extractor import extract_features
from app.engines.graph_engine import GraphEngine
from app.engines.reason_codes import build_reasons
from app.engines.risk_scorer import assess_clusters, combine
from app.services.data_access import build_detection_scope

logger = logging.getLogger("fin06.detection")
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="detection")
_inflight: set[str] = set()  # batches submitted by this process


class Superseded(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # microseconds keep batch order exact


def _plain(value):
    """JSON-safe Python values (numpy and pandas scalars, NaN -> None)."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(v) for v in value]
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return None if not np.isfinite(value) else round(float(value), 6)
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    return value


def period_of(simulation: Simulation) -> tuple[datetime, datetime]:
    cfg = simulation.configuration
    return datetime.fromisoformat(cfg["period_start"]), datetime.fromisoformat(cfg["period_end"])


@dataclass
class ScopeAnalysis:
    scores: list[dict]
    reasons: list[dict]
    fingerprints: list[dict]
    clusters: list[dict]
    members: list[dict]
    stats: dict = field(default_factory=dict)


def analyse_scope(
    db: Session,
    simulation: Simulation,
    mode: str,
    bank_id: str | None,
    cfg: DetectionConfig = DEFAULT_CONFIG,
) -> ScopeAnalysis:
    """Run both engines for one scope and build the rows to store. Pure computation on
    observable data: ground truth is never loaded."""
    period_start, as_of = period_of(simulation)
    scope, id_map = build_detection_scope(db, simulation.simulation_id, period_start, as_of, mode, bank_id)
    fs = extract_features(scope, cfg)
    behaviour = BehaviourEngine(cfg).run(scope, fs)
    graph = GraphEngine(cfg).run(scope, fs)
    combined = combine(behaviour.scores, graph.scores, cfg)
    node_banks = {n: d.get("bank_id") for n, d in graph.graph.nodes(data=True)}
    clusters = assess_clusters(combined, graph.communities, graph.community_sizes, fs.transactions, node_banks, cfg)
    cluster_of = {m: c for c in clusters if c["is_suspicious"] for m in c["suspicious_members"]}

    b_rows = behaviour.scores.to_dict("index")
    g_rows = graph.scores.to_dict("index")
    f_rows = fs.features.to_dict("index")
    gf_rows = graph.features.to_dict("index")
    c_rows = combined.to_dict("index")
    calculated_at = _now()
    scores, reasons, fingerprints = [], [], []
    for node in combined.index:
        ref = id_map[node]
        account_reasons = build_reasons(
            node, b_rows[node], g_rows[node], f_rows[node], gf_rows[node],
            fs.fingerprints[node], graph.evidence.get(node, {}), cluster_of.get(node), cfg,
        )
        primary = next((r["code"] for r in account_reasons if r["is_primary"]), None)
        c = c_rows[node]
        scores.append({
            "account_id": ref.account_id,
            "node_id": node,
            "bank_id": ref.bank_id,
            "account_type": ref.account_type,
            "behaviour_score": _plain(c["behaviour_score"]),
            "graph_score": _plain(c["graph_score"]),
            "anomaly_score": _plain(b_rows[node]["anomaly_score"]),
            "combined_score": float(c["combined_score"]),
            "risk_level": c["risk_level"],
            "evidence_complete": bool(c["evidence_complete"]),
            "cluster_id": graph.communities.get(node),
            "primary_reason": primary,
            "calculated_at": calculated_at,
            "component_scores": _plain({**b_rows[node], **g_rows[node]}),
            "feature_values": _plain({**f_rows[node], **{k: v for k, v in gf_rows[node].items()}}),
        })
        for r in account_reasons:
            reasons.append({
                "account_id": ref.account_id,
                "reason_code": r["code"],
                "title": r["title"],
                "source_engine": r["source"],
                "severity": r["severity"],
                "strength": r["strength"],
                "contribution": r["contribution"],
                "is_primary": r["is_primary"],
                "description": r["description"][:1000],
                "evidence_json": _plain(r["evidence"]),
            })
        fp = fs.fingerprints[node]
        fingerprints.append({
            "account_id": ref.account_id,
            "historical_features": _plain(fp["historical"]),
            "recent_features": _plain(fp["recent"]),
            "feature_changes": _plain(fp["changes"]),
            "history_sufficient": fp["history_sufficient"],
            "peak_activity_window": _plain(fp["peak_activity_window"]),
            "windows": _plain(fp["windows"]),
        })

    cluster_rows, members = [], []
    for c in clusters:
        cluster_rows.append({
            "cluster_id": c["cluster_id"],
            "community_size": c["community_size"],
            "member_count": len(c["suspicious_members"]),
            "bank_count": len(c["bank_ids"]),
            "bank_ids": c["bank_ids"],
            "transaction_count": c["transaction_count"],
            "transaction_volume": c["transaction_volume"],
            "cluster_risk": c["cluster_risk"],
            "is_suspicious": c["is_suspicious"],
            "supporting_evidence": _plain({**c["evidence"], "scored_members": c["scored_members"]}),
        })
        members += [{"cluster_id": c["cluster_id"], "account_id": id_map[m].account_id}
                    for m in c["suspicious_members"]]
    stats = {
        "scored_accounts": len(scores),
        "visible_transactions": len(fs.transactions),
        "graph_nodes": graph.graph.number_of_nodes(),
        "graph_edges": graph.graph.number_of_edges(),
        "model_info": _plain(behaviour.model),
        "data_quality": _plain(fs.data_quality),
    }
    return ScopeAnalysis(scores, reasons, fingerprints, cluster_rows, members, stats)


def _store(db: Session, run_id: str, analysis: ScopeAnalysis) -> None:
    def tag(rows):
        return [{**r, "run_id": run_id} for r in rows]

    if analysis.scores:
        db.execute(insert(AccountRiskScore), tag(analysis.scores))
    if analysis.reasons:
        db.execute(insert(AccountReason), tag(analysis.reasons))
    if analysis.fingerprints:
        db.execute(insert(BehaviouralFingerprint), tag(analysis.fingerprints))
    if analysis.clusters:
        db.execute(insert(DetectedCluster), tag(analysis.clusters))
    if analysis.members:
        db.execute(insert(ClusterMember), tag(analysis.members))


def delete_batches(db: Session, batch_ids: list[str]) -> None:
    if not batch_ids:
        return
    run_ids = select(DetectionRun.run_id).where(DetectionRun.batch_id.in_(batch_ids)).scalar_subquery()
    for model in (AccountReason, BehaviouralFingerprint, ClusterMember, DetectedCluster, AccountRiskScore):
        db.execute(delete(model).where(model.run_id.in_(run_ids)))
    db.execute(delete(DetectionRun).where(DetectionRun.batch_id.in_(batch_ids)))
    db.execute(delete(DetectionBatch).where(DetectionBatch.batch_id.in_(batch_ids)))


def delete_detection_for_simulations(db: Session, simulation_ids: list[str]) -> None:
    batch_ids = db.scalars(
        select(DetectionBatch.batch_id).where(DetectionBatch.simulation_id.in_(simulation_ids))
    ).all()
    delete_batches(db, list(batch_ids))


def _prune_batches(db: Session, simulation_id: str, keep: int) -> None:
    batches = db.scalars(
        select(DetectionBatch)
        .where(DetectionBatch.simulation_id == simulation_id, DetectionBatch.status.in_(("completed", "failed")))
        .order_by(DetectionBatch.requested_at.desc(), DetectionBatch.batch_id)
    ).all()
    stale = [b.batch_id for b in batches if not b.is_current][max(keep - 1, 0):]
    if stale:
        delete_batches(db, stale)
        db.commit()


def _fail(db: Session, batch_id: str, message: str) -> None:
    db.rollback()
    db.execute(
        update(DetectionRun)
        .where(DetectionRun.batch_id == batch_id, DetectionRun.status.in_(("queued", "running")))
        .values(status="failed", completed_at=_now(), error_message=message[:1000])
    )
    db.execute(
        update(DetectionBatch)
        .where(DetectionBatch.batch_id == batch_id)
        .values(status="failed", completed_at=_now(), error_message=message[:1000])
    )
    db.commit()


def run_batch(batch_id: str, cfg: DetectionConfig = DEFAULT_CONFIG) -> None:
    """Worker entry point. Never raises: failures are recorded on the batch."""
    try:
        with SessionLocal() as db:
            batch = db.get(DetectionBatch, batch_id)
            if batch is None or batch.status != "queued":
                return
            simulation = db.get(Simulation, batch.simulation_id)
            if simulation is None or not simulation.is_active:
                _fail(db, batch_id, "Superseded: the simulation is no longer active")
                return
            batch.status, batch.started_at = "running", _now()
            db.commit()
            started = time.perf_counter()
            banks = db.scalars(
                select(Bank.bank_id).where(Bank.simulation_id == simulation.simulation_id).order_by(Bank.bank_id)
            ).all()
            scopes = [("shared", None)] + [("single_bank", b) for b in banks]
            try:
                for mode, bank in scopes:
                    db.refresh(simulation)
                    if not simulation.is_active:
                        raise Superseded("Superseded: a newer simulation was activated")
                    _run_scope(db, batch, simulation, mode, bank, cfg)
                db.execute(
                    update(DetectionBatch)
                    .where(DetectionBatch.simulation_id == simulation.simulation_id, DetectionBatch.is_current.is_(True))
                    .values(is_current=False)
                )
                batch.status = "completed"
                batch.is_current = True
                batch.completed_at = _now()
                batch.execution_duration = round(time.perf_counter() - started, 3)
                db.commit()
                logger.info("Detection batch %s completed in %.2fs", batch_id, batch.execution_duration)
                from app.services import comparison_cache

                comparison_cache.clear()  # comparison results of older runs are no longer served
                _open_review_cases(db, batch_id)
                _prune_batches(db, simulation.simulation_id, get_settings().keep_detection_batches)
            except Exception as exc:  # noqa: BLE001 - recorded, previous results stay current
                logger.exception("Detection batch %s failed", batch_id)
                _fail(db, batch_id, str(exc) or exc.__class__.__name__)
    except Exception:  # noqa: BLE001
        logger.exception("Detection worker crashed for batch %s", batch_id)
    finally:
        _inflight.discard(batch_id)


def _open_review_cases(db: Session, batch_id: str) -> None:
    """Phase 5: open PENDING review cases for the new results. Idempotent; a failure is
    logged and never fails the detection batch."""
    try:
        from app.services.review_service import create_cases_for_batch

        create_cases_for_batch(db, batch_id)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("Could not open review cases for batch %s", batch_id)


def _run_scope(db, batch, simulation, mode, bank, cfg) -> None:
    run = DetectionRun(
        run_id=uuid.uuid4().hex,
        batch_id=batch.batch_id,
        simulation_id=simulation.simulation_id,
        visibility_mode=mode,
        bank_id=bank,
        scope_key="shared" if mode == "shared" else f"bank:{bank}",
        status="running",
        analysis_timestamp=batch.analysis_timestamp,
        started_at=_now(),
        configuration_version=batch.configuration_version,
    )
    db.add(run)
    db.commit()
    started = time.perf_counter()
    analysis = analyse_scope(db, simulation, mode, bank, cfg)
    _store(db, run.run_id, analysis)
    run.status = "completed"
    run.completed_at = _now()
    run.execution_duration = round(time.perf_counter() - started, 3)
    for key in ("scored_accounts", "visible_transactions", "graph_nodes", "graph_edges", "model_info", "data_quality"):
        setattr(run, key, analysis.stats[key])
    db.commit()


def request_detection(db: Session, simulation_id: str, cfg: DetectionConfig = DEFAULT_CONFIG) -> tuple[DetectionBatch, bool]:
    """Queue a batch unless one is already queued or running for this simulation.
    Returns (batch, created)."""
    existing = db.scalar(
        select(DetectionBatch).where(
            DetectionBatch.simulation_id == simulation_id,
            DetectionBatch.status.in_(("queued", "running")),
        )
    )
    if existing is not None:
        return existing, False
    simulation = db.get(Simulation, simulation_id)
    _, as_of = period_of(simulation)
    batch = DetectionBatch(
        batch_id=uuid.uuid4().hex,
        simulation_id=simulation_id,
        status="queued",
        requested_at=_now(),
        configuration_version=cfg.fingerprint(),
        analysis_timestamp=as_of,
        is_current=False,
    )
    db.add(batch)
    db.commit()
    _inflight.add(batch.batch_id)
    _executor.submit(run_batch, batch.batch_id, cfg)
    return batch, True


def recover_stale_batches(db: Session) -> int:
    """Batches left queued/running by a previous process can never finish: mark them failed."""
    stale = [
        b for b in db.scalars(
            select(DetectionBatch).where(DetectionBatch.status.in_(("queued", "running")))
        ).all()
        if b.batch_id not in _inflight
    ]
    for b in stale:
        _fail(db, b.batch_id, "Interrupted: the server restarted before detection finished")
    return len(stale)


def ensure_detection(db: Session, simulation_id: str) -> None:
    has_current = db.scalar(
        select(DetectionBatch.batch_id).where(
            DetectionBatch.simulation_id == simulation_id, DetectionBatch.is_current.is_(True)
        )
    )
    if has_current is None:
        request_detection(db, simulation_id)
