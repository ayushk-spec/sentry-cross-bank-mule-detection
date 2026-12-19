"""Which stored detection runs the comparison uses, whether they are compatible, and the
per-account comparison table built from them.

Fair comparison: the single-bank runs and the shared run must come from the same
simulation, the same detection batch, the same analysis time and the same configuration
version. The threshold is applied identically to both at read time. Nothing here runs the
detection engines and nothing here reads ground truth.

Baseline: each account takes its single-bank result from ITS OWN bank's run. Single-bank
runs score only their own bank's accounts, so every account appears in the baseline at
most once and external counterparties are never counted.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.database.models import (
    AccountReason,
    AccountRiskScore,
    Bank,
    ClusterMember,
    DetectedCluster,
    DetectionBatch,
    DetectionRun,
    Simulation,
)
from app.services import comparison_cache
from app.services.detection_result_service import current_batch, latest_batch
from app.services.network_comparison import reach_table, simulation_graph
from app.services.simulation_service import require_active_simulation

STATUSES = ["NEWLY_FLAGGED", "FLAGGED_IN_BOTH", "NO_LONGER_FLAGGED", "UNFLAGGED_IN_BOTH", "INSUFFICIENT_DATA"]
RISK_LEVELS = ["low", "medium", "elevated", "high", "critical"]
SCORE_COLUMNS = ["behaviour_score", "graph_score", "anomaly_score", "combined_score", "risk_level",
                 "evidence_complete", "cluster_id", "primary_reason"]


@dataclass
class ComparisonContext:
    simulation: Simulation
    banks: list[tuple[str, str]]  # (bank_id, bank_name)
    readiness: str  # ready | partial | detection_running | detection_failed | not_run | unavailable
    batch: DetectionBatch | None = None
    latest: DetectionBatch | None = None
    shared_run: DetectionRun | None = None
    bank_runs: dict[str, DetectionRun] = field(default_factory=dict)  # compatible runs only
    missing_runs: list[str] = field(default_factory=list)
    incompatible_runs: list[dict] = field(default_factory=list)

    @property
    def available(self) -> bool:
        return self.readiness in ("ready", "partial")

    @property
    def key(self) -> tuple:
        """Identifies exactly which stored results are compared (cache key prefix)."""
        return (
            self.simulation.simulation_id,
            self.batch.batch_id if self.batch else None,
            self.shared_run.run_id if self.shared_run else None,
            self.shared_run.configuration_version if self.shared_run else None,
            tuple(sorted((b, r.run_id) for b, r in self.bank_runs.items())),
        )

    @property
    def bank_ids(self) -> list[str]:
        return [b for b, _ in self.banks]


def resolve_context(db: Session, simulation_id: str | None = None) -> ComparisonContext:
    simulation = require_active_simulation(db)
    if simulation_id and simulation_id != simulation.simulation_id:
        raise AppError(409, "simulation_mismatch",
                       "Results are only available for the active simulation.",
                       {"requested_simulation_id": simulation_id, "active_simulation_id": simulation.simulation_id})
    sim_id = simulation.simulation_id
    banks = [tuple(r) for r in db.execute(
        select(Bank.bank_id, Bank.bank_name).where(Bank.simulation_id == sim_id).order_by(Bank.bank_id)).all()]
    latest = latest_batch(db, sim_id)
    batch = current_batch(db, sim_id)
    if batch is None:
        status = latest.status if latest else None
        readiness = {"queued": "detection_running", "running": "detection_running",
                     "failed": "detection_failed"}.get(status, "not_run")
        return ComparisonContext(simulation, banks, readiness, latest=latest,
                                 missing_runs=["shared"] + [f"bank:{b}" for b, _ in banks])

    runs = {r.scope_key: r for r in db.scalars(select(DetectionRun).where(DetectionRun.batch_id == batch.batch_id))}
    ctx = ComparisonContext(simulation, banks, "ready", batch=batch, latest=latest)
    shared = runs.get("shared")
    shared_issues = []
    if shared is None:
        ctx.missing_runs.append("shared")
    else:
        if shared.status != "completed":
            shared_issues.append(f"status is {shared.status}")
        if shared.simulation_id != sim_id or shared.visibility_mode != "shared":
            shared_issues.append("not a shared-view run of this simulation")
        if shared.configuration_version != batch.configuration_version:
            shared_issues.append("configuration version differs from its batch")
        if shared_issues:
            ctx.incompatible_runs.append({"scope": "shared", "run_id": shared.run_id, "reasons": shared_issues})
        else:
            ctx.shared_run = shared
    for bank_id, _ in banks:
        key = f"bank:{bank_id}"
        run = runs.get(key)
        if run is None:
            ctx.missing_runs.append(key)
            continue
        issues = []
        if run.status != "completed":
            issues.append(f"status is {run.status}")
        if run.simulation_id != sim_id or run.visibility_mode != "single_bank" or run.bank_id != bank_id:
            issues.append("not this bank's single-bank run of this simulation")
        if ctx.shared_run is not None:
            if run.analysis_timestamp != ctx.shared_run.analysis_timestamp:
                issues.append("analysis timestamp differs from the shared run")
            if run.configuration_version != ctx.shared_run.configuration_version:
                issues.append("configuration version differs from the shared run")
        if issues:
            ctx.incompatible_runs.append({"scope": key, "run_id": run.run_id, "reasons": issues})
        else:
            ctx.bank_runs[bank_id] = run
    if ctx.shared_run is None:
        ctx.readiness = "unavailable"
    elif ctx.missing_runs or ctx.incompatible_runs:
        ctx.readiness = "partial"
    return ctx


def require_available(ctx: ComparisonContext) -> None:
    if not ctx.available:
        raise AppError(409, "comparison_not_available",
                       f"Cross-bank comparison is not available yet (readiness: {ctx.readiness}).",
                       {"readiness": ctx.readiness, "missing_runs": ctx.missing_runs,
                        "incompatible_runs": ctx.incompatible_runs})


def require_bank(ctx: ComparisonContext, bank_id: str | None) -> None:
    if bank_id is not None and bank_id not in ctx.bank_ids:
        raise AppError(404, "bank_not_found", f"Bank {bank_id!r} not found in the active simulation")


def classify_scores(single: pd.Series, shared: pd.Series, comparable: pd.Series, threshold: float) -> pd.Series:
    """Comparison status per account. Missing results are never treated as zero: an
    account without a compatible score in either view is INSUFFICIENT_DATA."""
    s_flag = single >= threshold
    h_flag = shared >= threshold
    out = np.select(
        [~comparable, ~s_flag & h_flag, s_flag & h_flag, s_flag & ~h_flag],
        ["INSUFFICIENT_DATA", "NEWLY_FLAGGED", "FLAGGED_IN_BOTH", "NO_LONGER_FLAGGED"],
        default="UNFLAGGED_IN_BOTH",
    )
    return pd.Series(out, index=single.index)


def _scores(db: Session, run_ids: list[str]) -> pd.DataFrame:
    if not run_ids:
        return pd.DataFrame(columns=["run_id", "account_id", "bank_id", *SCORE_COLUMNS])
    rows = db.execute(
        select(AccountRiskScore.run_id, AccountRiskScore.account_id, AccountRiskScore.bank_id,
               *[getattr(AccountRiskScore, c) for c in SCORE_COLUMNS])
        .where(AccountRiskScore.run_id.in_(run_ids))
    ).all()
    return pd.DataFrame(rows, columns=["run_id", "account_id", "bank_id", *SCORE_COLUMNS])


def _reason_sets(db: Session, run_ids: list[str]) -> dict[tuple[str, str], frozenset]:
    out: dict[tuple[str, str], set] = {}
    if run_ids:
        for run_id, account_id, code in db.execute(
            select(AccountReason.run_id, AccountReason.account_id, AccountReason.reason_code)
            .where(AccountReason.run_id.in_(run_ids))
        ).all():
            out.setdefault((run_id, account_id), set()).add(code)
    return {k: frozenset(v) for k, v in out.items()}


def suspicious_memberships(db: Session, run_ids: list[str]) -> set[tuple[str, str]]:
    """(run_id, account_id) for high-scoring members of clusters marked suspicious."""
    if not run_ids:
        return set()
    rows = db.execute(
        select(ClusterMember.run_id, ClusterMember.account_id)
        .join(DetectedCluster, and_(DetectedCluster.run_id == ClusterMember.run_id,
                                    DetectedCluster.cluster_id == ClusterMember.cluster_id))
        .where(ClusterMember.run_id.in_(run_ids), DetectedCluster.is_suspicious.is_(True))
    ).all()
    return {(r, a) for r, a in rows}


def view_scores(db: Session, ctx: ComparisonContext) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """Stored scores of the shared run and the own-bank single-bank baseline, each indexed
    by account_id, plus the number of baseline rows dropped as duplicates. Shared with the
    evaluation module so both use exactly the same baseline rules."""
    shared_id = ctx.shared_run.run_id
    bank_run_ids = {r.run_id: b for b, r in ctx.bank_runs.items()}
    scores = _scores(db, [shared_id, *bank_run_ids])
    shared = scores[scores["run_id"] == shared_id].set_index("account_id")
    single = scores[scores["run_id"].isin(bank_run_ids)]
    # Own accounts only (defensive: a single-bank run never scores other banks' accounts).
    single = single[single["bank_id"] == single["run_id"].map(bank_run_ids)]
    duplicated = single["account_id"].duplicated(keep=False)
    return shared, single[~duplicated].set_index("account_id"), int(duplicated.sum())


def reason_sets(db: Session, run_ids: list[str]) -> dict[tuple[str, str], frozenset]:
    """{(run_id, account_id): reason codes} for the given runs."""
    return _reason_sets(db, run_ids)


def _build_table(db: Session, ctx: ComparisonContext) -> pd.DataFrame:
    g = simulation_graph(db, ctx.simulation.simulation_id)
    table = pd.DataFrame({
        "account_id": g.account_ids,
        "pseudonymous_id": g.node_ids,
        "bank_id": g.banks,
        "account_type": g.account_types,
    }).set_index("account_id")
    shared_id = ctx.shared_run.run_id
    bank_run_ids = {r.run_id: b for b, r in ctx.bank_runs.items()}
    shared, single, dropped = view_scores(db, ctx)

    for prefix, part in (("sh_", shared), ("sb_", single)):
        table[f"{prefix}present"] = table.index.isin(part.index)
        table[f"{prefix}run_id"] = part["run_id"].reindex(table.index)
        for c in SCORE_COLUMNS:
            table[f"{prefix}{c}"] = part[c].reindex(table.index)
    for prefix in ("sh_", "sb_"):
        for c in ("behaviour_score", "graph_score", "anomaly_score", "combined_score"):
            table[f"{prefix}{c}"] = pd.to_numeric(table[f"{prefix}{c}"], errors="coerce")
    table["comparable"] = (
        table["sh_present"] & table["sb_present"]
        & table["sh_evidence_complete"].eq(True) & table["sb_evidence_complete"].eq(True)
        & table["sh_combined_score"].notna() & table["sb_combined_score"].notna()
    )
    for name, col in (("risk_delta", "combined_score"), ("behaviour_delta", "behaviour_score"),
                      ("graph_delta", "graph_score"), ("anomaly_delta", "anomaly_score")):
        delta = (table[f"sh_{col}"] - table[f"sb_{col}"]).round(2)
        table[name] = delta.where(table["comparable"])

    reasons = _reason_sets(db, [shared_id, *bank_run_ids])
    empty = frozenset()
    table["sh_reasons"] = [reasons.get((shared_id, a), empty) for a in table.index]
    table["sb_reasons"] = [reasons.get((r, a), empty) if isinstance(r, str) else empty
                           for a, r in zip(table.index, table["sb_run_id"])]
    table["new_reasons"] = [tuple(sorted(s - b)) if c else () for s, b, c in
                            zip(table["sh_reasons"], table["sb_reasons"], table["comparable"])]
    table["removed_reasons"] = [tuple(sorted(b - s)) if c else () for s, b, c in
                                zip(table["sh_reasons"], table["sb_reasons"], table["comparable"])]

    susp = suspicious_memberships(db, [shared_id, *bank_run_ids])
    table["sh_in_suspicious_cluster"] = [(shared_id, a) in susp for a in table.index]
    table["sb_in_suspicious_cluster"] = [isinstance(r, str) and (r, a) in susp
                                         for a, r in zip(table.index, table["sb_run_id"])]
    table = table.join(reach_table(db, ctx.simulation.simulation_id))
    table.attrs["duplicate_baseline_rows_dropped"] = dropped
    return table.sort_index()


def comparison_table(db: Session, ctx: ComparisonContext) -> pd.DataFrame:
    """Threshold-independent comparison table, cached per set of compared runs."""
    require_available(ctx)
    return comparison_cache.get_or_compute(("table", *ctx.key), lambda: _build_table(db, ctx))


def with_status(table: pd.DataFrame, threshold: float) -> pd.DataFrame:
    """Adds threshold-dependent columns (a cheap copy; the cached table is not changed)."""
    t = table.copy()
    t["sb_flagged"] = (t["sb_combined_score"] >= threshold) & t["sb_present"]
    t["sh_flagged"] = (t["sh_combined_score"] >= threshold) & t["sh_present"]
    t["status"] = classify_scores(t["sb_combined_score"], t["sh_combined_score"], t["comparable"], threshold)
    return t


def run_status(db: Session, ctx: ComparisonContext) -> list[dict]:
    """Every expected run of the current batch with its state, for /status."""
    out = []
    scopes = [("shared", None)] + [(f"bank:{b}", b) for b in ctx.bank_ids]
    runs = {}
    if ctx.batch is not None:
        runs = {r.scope_key: r for r in db.scalars(select(DetectionRun).where(DetectionRun.batch_id == ctx.batch.batch_id))}
    incompatible = {i["scope"]: i["reasons"] for i in ctx.incompatible_runs}
    for key, bank in scopes:
        run = runs.get(key)
        out.append({
            "scope": key,
            "visibility_mode": "shared" if bank is None else "single_bank",
            "bank_id": bank,
            "run_id": run.run_id if run else None,
            "status": run.status if run else "missing",
            "analysis_timestamp": run.analysis_timestamp if run else None,
            "configuration_version": run.configuration_version if run else None,
            "scored_accounts": run.scored_accounts if run else None,
            "visible_transactions": run.visible_transactions if run else None,
            "compatible": bool(run) and key not in incompatible and run.status == "completed",
            "issues": incompatible.get(key, [] if run else ["no run in the current detection batch"]),
        })
    return out
