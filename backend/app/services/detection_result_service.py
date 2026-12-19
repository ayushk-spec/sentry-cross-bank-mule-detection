"""Read-side of detection: stored results for the active simulation's current batch.
No engine runs here. The flag threshold is applied at read time."""

import math
from dataclasses import dataclass

from sqlalchemy import Integer, and_, cast, exists, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import AMOUNT_UNIT, get_settings
from app.core.errors import AppError
from app.database.models import (
    Account,
    AccountReason,
    AccountRiskScore,
    BehaviouralFingerprint,
    ClusterMember,
    DetectedCluster,
    DetectionBatch,
    DetectionRun,
    Simulation,
    Transaction,
)
from app.schemas.detection import (
    RISK_LEVELS,
    AccountDetection,
    Alert,
    AlertPage,
    ClusterDetail,
    ClusterList,
    ClusterSummary,
    DetectionStatus,
    DetectionSummary,
    FingerprintResponse,
    HeatmapCell,
    HeatmapItem,
    HeatmapResponse,
    NetworkEdge,
    NetworkNode,
    NetworkResponse,
    ReasonBrief,
    ReasonOut,
    ScopeInfo,
    ScopeStatus,
    ScoredAccount,
    ScoredAccountPage,
)
from app.services import review_service
from app.services.simulation_service import require_active_simulation


@dataclass
class Scope:
    simulation: Simulation
    batch: DetectionBatch
    run: DetectionRun

    @property
    def info(self) -> ScopeInfo:
        return ScopeInfo(
            visibility_mode=self.run.visibility_mode,
            bank_id=self.run.bank_id,
            run_id=self.run.run_id,
            batch_id=self.batch.batch_id,
            analysis_timestamp=self.run.analysis_timestamp,
            configuration_version=self.run.configuration_version,
            completed_at=self.run.completed_at,
        )


def threshold_or_default(threshold: float | None) -> float:
    return get_settings().detection_threshold if threshold is None else float(threshold)


def current_batch(db: Session, simulation_id: str) -> DetectionBatch | None:
    return db.scalar(
        select(DetectionBatch).where(
            DetectionBatch.simulation_id == simulation_id, DetectionBatch.is_current.is_(True)
        )
    )


def latest_batch(db: Session, simulation_id: str) -> DetectionBatch | None:
    return db.scalar(
        select(DetectionBatch)
        .where(DetectionBatch.simulation_id == simulation_id)
        .order_by(DetectionBatch.requested_at.desc(), DetectionBatch.batch_id.desc())
        .limit(1)
    )


def resolve_scope(db: Session, mode: str, bank_id: str | None) -> Scope:
    simulation = require_active_simulation(db)
    batch = current_batch(db, simulation.simulation_id)
    if batch is None:
        latest = latest_batch(db, simulation.simulation_id)
        status = latest.status if latest else "not_run"
        raise AppError(409, "detection_not_available",
                       f"Detection results are not available yet (status: {status}).", {"status": status})
    if mode == "single_bank" and not bank_id:
        raise AppError(422, "bank_id_required", "visibility_mode=single_bank needs bank_id")
    key = "shared" if mode == "shared" else f"bank:{bank_id}"
    run = db.scalar(select(DetectionRun).where(DetectionRun.batch_id == batch.batch_id, DetectionRun.scope_key == key))
    if run is None:
        raise AppError(404, "bank_not_found", f"No detection scope for bank {bank_id!r}")
    return Scope(simulation, batch, run)


def _reasons_brief(db: Session, run_id: str, account_ids: list[str]) -> dict[str, list[ReasonBrief]]:
    out: dict[str, list[ReasonBrief]] = {a: [] for a in account_ids}
    if not account_ids:
        return out
    rows = db.scalars(
        select(AccountReason)
        .where(AccountReason.run_id == run_id, AccountReason.account_id.in_(account_ids))
        .order_by(AccountReason.account_id, AccountReason.contribution.desc(), AccountReason.reason_code)
    ).all()
    for r in rows:
        out[r.account_id].append(ReasonBrief(code=r.reason_code, title=r.title, severity=r.severity))
    return out


def _scored(row: AccountRiskScore, threshold: float, reasons: list[ReasonBrief]) -> ScoredAccount:
    return ScoredAccount(
        account_id=row.account_id,
        pseudonymous_id=row.node_id,
        bank_id=row.bank_id,
        account_type=row.account_type,
        behaviour_score=row.behaviour_score,
        graph_score=row.graph_score,
        anomaly_score=row.anomaly_score,
        combined_score=row.combined_score,
        risk_level=row.risk_level,
        flagged=row.combined_score >= threshold,
        primary_reason=row.primary_reason,
        cluster_id=row.cluster_id,
        reasons=reasons,
    )


SORTS = {
    "combined_desc": (AccountRiskScore.combined_score.desc(), AccountRiskScore.account_id),
    "combined_asc": (AccountRiskScore.combined_score.asc(), AccountRiskScore.account_id),
    "behaviour_desc": (AccountRiskScore.behaviour_score.desc(), AccountRiskScore.account_id),
    "graph_desc": (AccountRiskScore.graph_score.desc(), AccountRiskScore.account_id),
    "account_id": (AccountRiskScore.account_id,),
}


def list_scored_accounts(db, scope: Scope, *, threshold, bank_id, risk_level, min_score, max_score,
                         reason_code, cluster_id, search, flagged_only, sort, page, page_size) -> ScoredAccountPage:
    run_id = scope.run.run_id
    stmt = select(AccountRiskScore).where(AccountRiskScore.run_id == run_id)
    if bank_id and scope.run.visibility_mode == "shared":
        stmt = stmt.where(AccountRiskScore.bank_id == bank_id)
    if risk_level:
        stmt = stmt.where(AccountRiskScore.risk_level == risk_level)
    if min_score is not None:
        stmt = stmt.where(AccountRiskScore.combined_score >= min_score)
    if max_score is not None:
        stmt = stmt.where(AccountRiskScore.combined_score <= max_score)
    if flagged_only:
        stmt = stmt.where(AccountRiskScore.combined_score >= threshold)
    if cluster_id:
        stmt = stmt.where(AccountRiskScore.cluster_id == cluster_id)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(or_(AccountRiskScore.account_id.ilike(pattern), AccountRiskScore.node_id.ilike(pattern)))
    if reason_code:
        stmt = stmt.where(
            exists().where(
                AccountReason.run_id == AccountRiskScore.run_id,
                AccountReason.account_id == AccountRiskScore.account_id,
                AccountReason.reason_code == reason_code,
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(*SORTS[sort]).offset((page - 1) * page_size).limit(page_size)).all()
    reasons = _reasons_brief(db, run_id, [r.account_id for r in rows])
    return ScoredAccountPage(
        items=[_scored(r, threshold, reasons[r.account_id]) for r in rows],
        total=total, page=page, page_size=page_size,
        pages=math.ceil(total / page_size) if total else 0,
        scope=scope.info, threshold=threshold,
    )


def _score_row(db, scope: Scope, account_id: str) -> AccountRiskScore:
    row = db.get(AccountRiskScore, (scope.run.run_id, account_id))
    if row is None:
        where = "the shared view" if scope.run.visibility_mode == "shared" else f"bank {scope.run.bank_id}"
        raise AppError(404, "account_not_scored", f"Account {account_id!r} is not scored in {where}.")
    return row


def _cluster_summary(c: DetectedCluster) -> ClusterSummary:
    return ClusterSummary(
        cluster_id=c.cluster_id, community_size=c.community_size, member_count=c.member_count,
        bank_count=c.bank_count, bank_ids=c.bank_ids, transaction_count=c.transaction_count,
        transaction_volume=c.transaction_volume, cluster_risk=c.cluster_risk,
        is_suspicious=c.is_suspicious, supporting_evidence=c.supporting_evidence,
    )


def account_detail(db, scope: Scope, account_id: str, threshold: float) -> AccountDetection:
    row = _score_row(db, scope, account_id)
    reasons = db.scalars(
        select(AccountReason)
        .where(AccountReason.run_id == row.run_id, AccountReason.account_id == account_id)
        .order_by(AccountReason.contribution.desc(), AccountReason.reason_code)
    ).all()
    cluster = db.get(DetectedCluster, (row.run_id, row.cluster_id)) if row.cluster_id else None
    return AccountDetection(
        scope=scope.info, threshold=threshold,
        account_id=row.account_id, pseudonymous_id=row.node_id, bank_id=row.bank_id,
        account_type=row.account_type, behaviour_score=row.behaviour_score, graph_score=row.graph_score,
        anomaly_score=row.anomaly_score, combined_score=row.combined_score, risk_level=row.risk_level,
        flagged=row.combined_score >= threshold, evidence_complete=row.evidence_complete,
        primary_reason=row.primary_reason,
        reasons=[ReasonOut(code=r.reason_code, title=r.title, severity=r.severity, description=r.description,
                           source=r.source_engine, strength=r.strength, contribution=r.contribution,
                           is_primary=r.is_primary, evidence=r.evidence_json) for r in reasons],
        cluster_id=row.cluster_id,
        community_size=row.feature_values.get("community_size"),
        cluster=_cluster_summary(cluster) if cluster else None,
        component_scores=row.component_scores,
        feature_values=row.feature_values,
        review=review_service.review_link(db, row.run_id, row.account_id),
    )


def fingerprint(db, scope: Scope, account_id: str) -> FingerprintResponse:
    _score_row(db, scope, account_id)
    fp = db.get(BehaviouralFingerprint, (scope.run.run_id, account_id))
    return FingerprintResponse(
        scope=scope.info, account_id=account_id, amount_unit=AMOUNT_UNIT,
        historical=fp.historical_features, recent=fp.recent_features, changes=fp.feature_changes,
        history_sufficient=fp.history_sufficient, peak_activity_window=fp.peak_activity_window,
        windows=fp.windows,
    )


def _visibility_filter(scope: Scope):
    clauses = [Transaction.simulation_id == scope.simulation.simulation_id]
    if scope.run.visibility_mode == "single_bank":
        bank = scope.run.bank_id
        clauses.append(or_(Transaction.sender_bank_id == bank, Transaction.receiver_bank_id == bank))
    return and_(*clauses)


def _pair_edges(db, scope: Scope, where):
    return db.execute(
        select(
            Transaction.sender_account_id,
            Transaction.receiver_account_id,
            func.sum(Transaction.amount),
            func.count(),
            func.min(Transaction.timestamp),
            func.max(Transaction.timestamp),
            func.max(cast(Transaction.is_cross_bank, Integer)),
        )
        .where(_visibility_filter(scope), where)
        .group_by(Transaction.sender_account_id, Transaction.receiver_account_id)
        .order_by(func.sum(Transaction.amount).desc())
    ).all()


def _node_views(db, scope: Scope, account_ids, threshold, hops: dict | None = None, center=None) -> dict[str, NetworkNode]:
    accounts = db.execute(
        select(Account.account_id, Account.pseudonymous_id, Account.bank_id, Account.account_type)
        .where(Account.simulation_id == scope.simulation.simulation_id, Account.account_id.in_(list(account_ids)))
    ).all()
    scores = {
        s.account_id: s for s in db.scalars(
            select(AccountRiskScore).where(AccountRiskScore.run_id == scope.run.run_id,
                                           AccountRiskScore.account_id.in_(list(account_ids)))
        ).all()
    }
    single = scope.run.visibility_mode == "single_bank"
    views = {}
    for account_id, pseudo, bank, account_type in accounts:
        external = single and bank != scope.run.bank_id
        s = scores.get(account_id)
        views[account_id] = NetworkNode(
            id=pseudo if external else account_id,
            account_id=None if external else account_id,
            pseudonymous_id=pseudo,
            bank_id=bank,
            account_type="external" if external else account_type,
            external=external,
            scored=s is not None,
            risk_score=s.combined_score if s else None,
            risk_level=s.risk_level if s else None,
            flagged=(s.combined_score >= threshold) if s else None,
            cluster_id=s.cluster_id if s else None,
            hop=(hops or {}).get(account_id, 0),
            is_center=account_id == center,
        )
    return views


def _edge(views, s, r, total, count, first, last, cross) -> NetworkEdge:
    source, target = views[s].id, views[r].id
    return NetworkEdge(id=f"E-{source}-{target}", source=source, target=target, total_amount=int(total),
                       transaction_count=int(count), first_timestamp=first, last_timestamp=last, cross_bank=bool(cross))


def network(db, scope: Scope, account_id: str, hops: int, max_nodes: int, max_edges: int, threshold: float) -> NetworkResponse:
    _score_row(db, scope, account_id)  # only accounts scored in this scope can be explored
    hop_of = {account_id: 0}
    pairs: dict = {}
    frontier = [account_id]
    truncated = False
    for hop in range(1, hops + 1):
        if not frontier:
            break
        rows = _pair_edges(db, scope, or_(Transaction.sender_account_id.in_(frontier),
                                          Transaction.receiver_account_id.in_(frontier)))
        nxt = []
        for row in rows:
            s, r = row[0], row[1]
            for endpoint in (s, r):
                if endpoint not in hop_of:
                    if len(hop_of) >= max_nodes:
                        truncated = True
                        continue
                    hop_of[endpoint] = hop
                    nxt.append(endpoint)
            if s in hop_of and r in hop_of:
                pairs[(s, r)] = row
        frontier = nxt
    ordered = sorted(pairs.values(), key=lambda row: (account_id not in (row[0], row[1]), -int(row[2])))
    if len(ordered) > max_edges:
        truncated = True
        ordered = ordered[:max_edges]
    views = _node_views(db, scope, hop_of.keys(), threshold, hop_of, account_id)
    edges = [_edge(views, *row) for row in ordered]
    return NetworkResponse(
        scope=scope.info, center=views[account_id].id, hops=hops, max_nodes=max_nodes, max_edges=max_edges,
        truncated=truncated, nodes=sorted(views.values(), key=lambda n: (n.hop, n.id)), edges=edges,
    )


def heatmap(db, scope: Scope, threshold: float, bank_id: str | None) -> HeatmapResponse:
    stmt = select(
        AccountRiskScore.account_id, AccountRiskScore.bank_id, AccountRiskScore.account_type,
        AccountRiskScore.combined_score, AccountRiskScore.risk_level, AccountRiskScore.cluster_id,
        AccountRiskScore.primary_reason,
    ).where(AccountRiskScore.run_id == scope.run.run_id)
    if bank_id and scope.run.visibility_mode == "shared":
        stmt = stmt.where(AccountRiskScore.bank_id == bank_id)
    rows = db.execute(stmt.order_by(AccountRiskScore.bank_id, AccountRiskScore.combined_score.desc())).all()
    matrix: dict[str, dict[str, int]] = {}
    items = []
    review = review_service.statuses_for_run(db, scope.run.run_id)
    for a, b, t, score, level, cid, reason in rows:
        matrix.setdefault(b, {lvl: 0 for lvl in RISK_LEVELS})[level] += 1
        case_id, review_status = review.get(a, (None, None))
        items.append(HeatmapItem(account_id=a, bank_id=b, account_type=t, combined_score=score, risk_level=level,
                                 flagged=score >= threshold, cluster_id=cid, primary_reason=reason,
                                 review_status=review_status, case_id=case_id))
    return HeatmapResponse(scope=scope.info, threshold=threshold, risk_levels=RISK_LEVELS,
                           matrix=[HeatmapCell(bank_id=b, counts=c) for b, c in sorted(matrix.items())], items=items)


def clusters(db, scope: Scope, include_all: bool) -> ClusterList:
    stmt = select(DetectedCluster).where(DetectedCluster.run_id == scope.run.run_id)
    if not include_all:
        stmt = stmt.where(DetectedCluster.is_suspicious.is_(True))
    rows = db.scalars(stmt.order_by(DetectedCluster.cluster_risk.desc(), DetectedCluster.cluster_id)).all()
    return ClusterList(scope=scope.info, items=[_cluster_summary(c) for c in rows])


def cluster_detail(db, scope: Scope, cluster_id: str, threshold: float) -> ClusterDetail:
    cluster = db.get(DetectedCluster, (scope.run.run_id, cluster_id))
    if cluster is None:
        raise AppError(404, "cluster_not_found", f"Cluster {cluster_id!r} not found in this scope")
    member_ids = db.scalars(
        select(ClusterMember.account_id).where(ClusterMember.run_id == scope.run.run_id,
                                               ClusterMember.cluster_id == cluster_id)
    ).all()
    rows = db.scalars(
        select(AccountRiskScore)
        .where(AccountRiskScore.run_id == scope.run.run_id, AccountRiskScore.account_id.in_(member_ids))
        .order_by(AccountRiskScore.combined_score.desc())
    ).all()
    reasons = _reasons_brief(db, scope.run.run_id, list(member_ids))
    edges = []
    if member_ids:
        pairs = _pair_edges(db, scope, and_(Transaction.sender_account_id.in_(member_ids),
                                            Transaction.receiver_account_id.in_(member_ids)))
        views = _node_views(db, scope, member_ids, threshold)
        edges = [_edge(views, *row) for row in pairs]
    return ClusterDetail(**_cluster_summary(cluster).model_dump(), scope=scope.info,
                         members=[_scored(r, threshold, reasons[r.account_id]) for r in rows], edges=edges)


def alerts(db, scope: Scope, *, threshold, bank_id, risk_level, reason_code, page, page_size) -> AlertPage:
    stmt = select(AccountRiskScore).where(AccountRiskScore.run_id == scope.run.run_id,
                                          AccountRiskScore.combined_score >= threshold)
    if bank_id and scope.run.visibility_mode == "shared":
        stmt = stmt.where(AccountRiskScore.bank_id == bank_id)
    if risk_level:
        stmt = stmt.where(AccountRiskScore.risk_level == risk_level)
    if reason_code:
        stmt = stmt.where(
            exists().where(AccountReason.run_id == AccountRiskScore.run_id,
                           AccountReason.account_id == AccountRiskScore.account_id,
                           AccountReason.reason_code == reason_code)
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(AccountRiskScore.combined_score.desc(), AccountRiskScore.account_id)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    titles = dict(db.execute(
        select(AccountReason.account_id, AccountReason.title).where(
            AccountReason.run_id == scope.run.run_id, AccountReason.is_primary.is_(True),
            AccountReason.account_id.in_([r.account_id for r in rows]))
    ).all())
    items = [Alert(alert_id=f"ALT-{scope.run.run_id[:8]}-{r.account_id}", account_id=r.account_id, bank_id=r.bank_id,
                   account_type=r.account_type, risk_score=r.combined_score, risk_level=r.risk_level,
                   reason_code=r.primary_reason, reason_title=titles.get(r.account_id), cluster_id=r.cluster_id,
                   detected_at=scope.run.completed_at, analysis_timestamp=scope.run.analysis_timestamp) for r in rows]
    return AlertPage(items=items, total=total, page=page, page_size=page_size,
                     pages=math.ceil(total / page_size) if total else 0, scope=scope.info, threshold=threshold)


def _scope_numbers(db, run_id: str, threshold: float) -> dict:
    total, flagged, avg, incomplete = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(cast(AccountRiskScore.combined_score >= threshold, Integer)), 0),
            func.coalesce(func.avg(AccountRiskScore.combined_score), 0.0),
            func.coalesce(func.sum(cast(AccountRiskScore.evidence_complete.is_(False), Integer)), 0),
        ).where(AccountRiskScore.run_id == run_id)
    ).one()
    dist = {lvl: 0 for lvl in RISK_LEVELS}
    for level, n in db.execute(
        select(AccountRiskScore.risk_level, func.count()).where(AccountRiskScore.run_id == run_id)
        .group_by(AccountRiskScore.risk_level)
    ).all():
        dist[level] = n
    suspicious = db.scalar(select(func.count()).where(DetectedCluster.run_id == run_id,
                                                      DetectedCluster.is_suspicious.is_(True)))
    return {"total": total, "flagged": int(flagged), "average": round(float(avg), 2),
            "incomplete": int(incomplete), "distribution": dist, "suspicious_clusters": suspicious}


def summary(db, scope: Scope, threshold: float) -> DetectionSummary:
    n = _scope_numbers(db, scope.run.run_id, threshold)
    reasons = dict(db.execute(
        select(AccountRiskScore.primary_reason, func.count())
        .where(AccountRiskScore.run_id == scope.run.run_id, AccountRiskScore.combined_score >= threshold,
               AccountRiskScore.primary_reason.is_not(None))
        .group_by(AccountRiskScore.primary_reason)
    ).all())
    latest = latest_batch(db, scope.simulation.simulation_id)
    return DetectionSummary(
        scope=scope.info, detection_status=latest.status if latest else "completed", threshold=threshold,
        total_scored_accounts=n["total"], flagged_accounts=n["flagged"], risk_distribution=n["distribution"],
        suspicious_clusters=n["suspicious_clusters"], average_risk_score=n["average"],
        evidence_incomplete_accounts=n["incomplete"], primary_reasons_of_flagged=reasons,
    )


def status(db, threshold: float) -> DetectionStatus:
    simulation = require_active_simulation(db)
    latest = latest_batch(db, simulation.simulation_id)
    current = current_batch(db, simulation.simulation_id)
    scopes = []
    if latest is not None:
        runs = db.scalars(select(DetectionRun).where(DetectionRun.batch_id == latest.batch_id)
                          .order_by(DetectionRun.started_at, DetectionRun.scope_key)).all()
        scopes = [ScopeStatus(run_id=r.run_id, visibility_mode=r.visibility_mode, bank_id=r.bank_id, status=r.status,
                              execution_duration=r.execution_duration, scored_accounts=r.scored_accounts,
                              visible_transactions=r.visible_transactions, started_at=r.started_at,
                              completed_at=r.completed_at, error_message=r.error_message) for r in runs]
    modes, completed = [], []
    if current is not None:
        for r in db.scalars(select(DetectionRun).where(DetectionRun.batch_id == current.batch_id,
                                                       DetectionRun.status == "completed")
                            .order_by(DetectionRun.scope_key)).all():
            n = _scope_numbers(db, r.run_id, threshold)
            completed.append(r.scope_key)
            modes.append({"visibility_mode": r.visibility_mode, "bank_id": r.bank_id, "run_id": r.run_id,
                          "scored_accounts": n["total"], "flagged_accounts": n["flagged"],
                          "suspicious_clusters": n["suspicious_clusters"]})
    return DetectionStatus(
        simulation_id=simulation.simulation_id,
        status=latest.status if latest else "not_run",
        batch_id=latest.batch_id if latest else None,
        results_available=current is not None,
        results_batch_id=current.batch_id if current else None,
        analysis_timestamp=(current or latest).analysis_timestamp if (current or latest) else None,
        configuration_version=(current or latest).configuration_version if (current or latest) else None,
        threshold=threshold,
        requested_at=latest.requested_at if latest else None,
        started_at=latest.started_at if latest else None,
        completed_at=latest.completed_at if latest else None,
        execution_duration=latest.execution_duration if latest else None,
        error_message=latest.error_message if latest else None,
        available_modes=modes,
        completed_scopes=completed,
        scopes=scopes,
    )


def overview_fields(db, simulation: Simulation, threshold: float) -> dict:
    latest = latest_batch(db, simulation.simulation_id)
    current = current_batch(db, simulation.simulation_id)
    fields = {"detection_status": latest.status if latest else "not_run",
              "detection_results_available": current is not None, "detection_threshold": threshold,
              "flagged_accounts": None, "suspicious_clusters": None, "risk_distribution": None,
              "average_risk_score": None}
    if current is None:
        return fields
    run = db.scalar(select(DetectionRun).where(DetectionRun.batch_id == current.batch_id,
                                               DetectionRun.scope_key == "shared"))
    if run is None:
        return fields
    n = _scope_numbers(db, run.run_id, threshold)
    fields.update(flagged_accounts=n["flagged"], suspicious_clusters=n["suspicious_clusters"],
                  risk_distribution=n["distribution"], average_risk_score=n["average"])
    return fields
