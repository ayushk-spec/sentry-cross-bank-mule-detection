"""Performance evaluation: stored predictions versus synthetic ground truth.

Read-only. It reuses the compatible runs chosen by the cross-bank comparison
(comparison_context.resolve_context) and the same own-bank baseline
(comparison_context.view_scores). Labels come only from app/evaluation/ground_truth.py.
Thresholds are applied at read time; nothing is re-scored, re-trained or written.

Populations
  single view   accounts with a stored score in that view's compatible run and a
                consistent ground-truth label
  comparison    accounts the cross-bank comparison can compare (score with complete
                evidence in both views) and a consistent label; both views are evaluated
                on exactly this set
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.database.models import (
    Account,
    AccountRiskScore,
    ClusterMember,
    DetectedCluster,
    DetectionRun,
    Simulation,
)
from app.evaluation import ground_truth as gt
from app.evaluation.comparison_evaluation import account_transitions, differences, ring_moves
from app.evaluation.confusion_matrix import confusion
from app.evaluation.metrics import classification_metrics, clean, percentage_points, ranking_metrics
from app.evaluation.pattern_evaluation import pattern_performance
from app.evaluation.ring_evaluation import MIN_JACCARD, TOGETHER_SHARE, RingView, evaluate_view
from app.evaluation.threshold_analysis import candidates, pr_points, roc_points, sweep, threshold_grid
from app.services import comparison_cache
from app.services.comparison_context import (
    ComparisonContext,
    reason_sets,
    require_bank,
    resolve_context,
    view_scores,
)
from app.services.detection_result_service import current_batch, threshold_or_default

VIEWS = {"single_bank": "sb_", "shared": "sh_"}
ACCOUNT_TYPES = [("individual", "Ordinary users"), ("merchant", "Merchants"), ("payroll", "Payroll accounts"),
                 ("remittance", "Remittance accounts")]
DATA_NOTE = ("All figures come from a synthetic simulation with planted labels. They show how this prototype "
             "behaves on generated data and do not establish real-world banking performance.")
THRESHOLD_NOTE = ("The evaluation threshold is independent of the operational alert threshold; changing it here "
                  "does not change alerts, investigation results or stored scores.")


# ---------------------------------------------------------------- data
@dataclass
class EvalData:
    ctx: ComparisonContext
    frame: pd.DataFrame
    rings: pd.DataFrame
    clusters: dict[str, dict[str, frozenset]]
    label_rows: int
    fingerprint: str
    duplicate_predictions_dropped: int


def _suspicious_clusters(db: Session, ctx: ComparisonContext) -> dict[str, dict[str, frozenset]]:
    """Detected suspicious clusters per view: key -> high-scoring member account IDs.
    Single-bank clusters stay separate per bank ("BANK_A/CL-003")."""
    run_bank = {ctx.shared_run.run_id: None, **{r.run_id: b for b, r in ctx.bank_runs.items()}}
    rows = db.execute(
        select(ClusterMember.run_id, ClusterMember.cluster_id, ClusterMember.account_id)
        .join(DetectedCluster, and_(DetectedCluster.run_id == ClusterMember.run_id,
                                    DetectedCluster.cluster_id == ClusterMember.cluster_id))
        .where(ClusterMember.run_id.in_(list(run_bank)), DetectedCluster.is_suspicious.is_(True))
    ).all()
    out: dict[str, dict[str, set]] = {"shared": {}, "single_bank": {}}
    for run_id, cluster_id, account_id in rows:
        bank = run_bank[run_id]
        view, key = ("shared", cluster_id) if bank is None else ("single_bank", f"{bank}/{cluster_id}")
        out[view].setdefault(key, set()).add(account_id)
    return {v: {k: frozenset(m) for k, m in c.items()} for v, c in out.items()}


def _build(db: Session, ctx: ComparisonContext, rows: pd.DataFrame, fingerprint: str) -> EvalData:
    sim_id = ctx.simulation.simulation_id
    accounts = pd.DataFrame(
        db.execute(select(Account.account_id, Account.bank_id, Account.account_type)
                   .where(Account.simulation_id == sim_id)).all(),
        columns=["account_id", "bank_id", "account_type"]).set_index("account_id").sort_index()
    labels = gt.aggregate_labels(rows)
    frame = accounts.join(labels, how="left")
    frame["has_truth"] = frame["is_mule"].notna()
    frame["consistent"] = frame["consistent"].eq(True)
    frame["is_mule"] = frame["is_mule"].eq(True)
    empty = frozenset()
    for col in ("patterns", "rings"):
        frame[col] = [v if isinstance(v, frozenset) else empty for v in frame[col]]
    frame["labelled"] = frame["has_truth"] & frame["consistent"]

    shared, single, dropped = view_scores(db, ctx)
    run_ids = [ctx.shared_run.run_id, *[r.run_id for r in ctx.bank_runs.values()]]
    reasons = reason_sets(db, run_ids)
    for prefix, part in (("sh_", shared), ("sb_", single)):
        run = part["run_id"].reindex(frame.index)
        frame[f"{prefix}score"] = pd.to_numeric(part["combined_score"].reindex(frame.index), errors="coerce")
        frame[f"{prefix}present"] = frame.index.isin(part.index) & frame[f"{prefix}score"].notna()
        frame[f"{prefix}evidence_complete"] = part["evidence_complete"].reindex(frame.index).eq(True)
        frame[f"{prefix}primary_reason"] = part["primary_reason"].reindex(frame.index)
        frame[f"{prefix}reasons"] = [reasons.get((r, a), empty) if isinstance(r, str) else empty
                                     for a, r in zip(frame.index, run)]
    frame["comparable"] = (frame["sh_present"] & frame["sb_present"]
                           & frame["sh_evidence_complete"] & frame["sb_evidence_complete"])

    ring_table = gt.rings(rows)
    valid = set(frame.index[frame["labelled"] & frame["is_mule"]])
    ring_table["members"] = [tuple(m for m in members if m in valid) for members in ring_table["members"]]
    ring_table["banks"] = [sorted({frame.at[m, "bank_id"] for m in members}) for members in ring_table["members"]]
    return EvalData(ctx, frame, ring_table, _suspicious_clusters(db, ctx), len(rows), fingerprint, dropped)


def resolve(db: Session, simulation_id: str | None = None) -> ComparisonContext:
    return resolve_context(db, simulation_id)


def missing_prerequisites(ctx: ComparisonContext, label_rows: int) -> list[str]:
    missing = []
    if not ctx.available:
        missing.append("detection_results")
    if label_rows == 0:
        missing.append("ground_truth_labels")
    return missing


def load(db: Session, ctx: ComparisonContext) -> EvalData:
    rows = gt.load_rows(db, ctx.simulation.simulation_id)
    missing = missing_prerequisites(ctx, len(rows))
    if missing:
        raise AppError(409, "evaluation_not_available",
                       f"Evaluation is not available yet (missing: {', '.join(missing)}).",
                       {"readiness": ctx.readiness, "missing_prerequisites": missing,
                        "missing_runs": ctx.missing_runs, "incompatible_runs": ctx.incompatible_runs})
    fp = gt.fingerprint(rows)
    return comparison_cache.get_or_compute(("evaluation-data", *ctx.key, fp), lambda: _build(db, ctx, rows, fp))


def scope(data: EvalData) -> dict:
    ctx = data.ctx
    return {
        "simulation_id": ctx.simulation.simulation_id,
        "batch_id": ctx.batch.batch_id,
        "shared_run_id": ctx.shared_run.run_id,
        "single_bank_run_ids": {b: r.run_id for b, r in sorted(ctx.bank_runs.items())},
        "analysis_timestamp": ctx.shared_run.analysis_timestamp,
        "configuration_version": ctx.shared_run.configuration_version,
        "readiness": ctx.readiness,
        "label_version": data.fingerprint,
    }


# ---------------------------------------------------------------- populations
def _base(data: EvalData, bank_id: str | None) -> pd.DataFrame:
    f = data.frame
    return f if bank_id is None else f[f["bank_id"] == bank_id]


def population(data: EvalData, view: str, bank_id: str | None) -> tuple[pd.DataFrame, dict]:
    """(evaluated accounts, population block). view: single_bank | shared | both."""
    base = _base(data, bank_id)
    if view == "both":
        has_pred = base["sh_present"] & base["sb_present"]
        usable = base["comparable"]
    else:
        has_pred = base[f"{VIEWS[view]}present"]
        usable = has_pred
    evaluated = usable & base["labelled"]
    excluded = {
        "missing_prediction": int((~has_pred).sum()),
        "incomplete_evidence": int((has_pred & ~usable).sum()),
        "missing_ground_truth": int((usable & ~base["has_truth"]).sum()),
        "inconsistent_ground_truth": int((usable & base["has_truth"] & ~base["consistent"]).sum()),
    }
    part = base[evaluated]
    block = {
        "accounts_in_scope": len(base),
        "evaluated_accounts": len(part),
        "actual_mules": int(part["is_mule"].sum()),
        "legitimate_accounts": int((~part["is_mule"]).sum()),
        "excluded": excluded,
        "excluded_total": sum(excluded.values()),
        "duplicate_predictions_dropped": data.duplicate_predictions_dropped if view != "shared" else 0,
    }
    return part, block


def view_result(part: pd.DataFrame, view: str, threshold: float, ranking: bool = False) -> dict:
    prefix = VIEWS[view]
    y = part["is_mule"].to_numpy(dtype=bool)
    s = part[f"{prefix}score"].to_numpy(dtype=float)
    c = confusion(y, s, threshold)
    values, undefined = classification_metrics(c)
    out = {"visibility_mode": view, "flagged_accounts": c.flagged, "confusion_matrix": c.as_dict(),
           "metrics": values, "undefined_metrics": undefined}
    if ranking:
        r, r_undefined = ranking_metrics(y, s)
        out["ranking"] = r
        out["undefined_metrics"] = {**undefined, **r_undefined}
    return out


def _ring_population(data: EvalData, view: str) -> pd.DataFrame:
    """Ring evaluation always uses every bank's members; bank_id only selects rings."""
    part, _ = population(data, view, None)
    return part


def ring_view(data: EvalData, view: str, threshold: float, bank_id: str | None = None,
              pop_view: str | None = None) -> RingView:
    part = _ring_population(data, pop_view or view)
    rings = data.rings
    if bank_id is not None:
        rings = rings[[bank_id in b for b in rings["banks"]]]
    scores = part[f"{VIEWS[view]}score"]
    return evaluate_view(rings, scores, data.clusters[view], threshold)


def _scope_name(bank_id):
    return "global" if bank_id is None else "selected_bank"


# ---------------------------------------------------------------- endpoints
def status(db: Session, ctx: ComparisonContext) -> dict:
    rows = gt.load_rows(db, ctx.simulation.simulation_id)
    missing = missing_prerequisites(ctx, len(rows))
    labels = gt.aggregate_labels(rows)
    ring_table = gt.rings(rows)
    patterns = sorted({p for ps in labels["patterns"] for p in ps}) if len(labels) else []
    validation = find_validation(db, ctx, "shared") if not missing else {"simulation": None, "rejected": []}
    if "detection_results" in missing:
        readiness = ctx.readiness  # detection_running / detection_failed / not_run / unavailable
    elif missing:
        readiness = "ground_truth_missing"
    else:
        readiness = ctx.readiness  # ready, or partial when some single-bank runs are unusable
    return {
        "evaluation_available": not missing,
        "readiness": readiness,
        "simulation_id": ctx.simulation.simulation_id,
        "detection_status": ctx.latest.status if ctx.latest else "not_run",
        "results_batch_id": ctx.batch.batch_id if ctx.batch else None,
        "shared_run_id": ctx.shared_run.run_id if ctx.shared_run else None,
        "single_bank_run_ids": {b: r.run_id for b, r in sorted(ctx.bank_runs.items())},
        "configuration_version": ctx.shared_run.configuration_version if ctx.shared_run else None,
        "analysis_timestamp": ctx.shared_run.analysis_timestamp if ctx.shared_run else None,
        "missing_prerequisites": missing,
        "missing_runs": ctx.missing_runs,
        "incompatible_runs": ctx.incompatible_runs,
        "ground_truth": {
            "available": len(rows) > 0,
            "label_rows": len(rows),
            "labelled_accounts": int(labels["consistent"].sum()) if len(labels) else 0,
            "inconsistent_accounts": int((~labels["consistent"]).sum()) if len(labels) else 0,
            "actual_mules": int((labels["is_mule"] & labels["consistent"]).sum()) if len(labels) else 0,
            "planted_rings": len(ring_table),
            "patterns_present": patterns,
            "version": gt.fingerprint(rows) if len(rows) else None,
        },
        "default_threshold": threshold_or_default(None),
        "independent_validation": {"available": validation["simulation"] is not None,
                                   "simulation_id": validation["simulation"].simulation_id
                                   if validation["simulation"] else None,
                                   "rejected": validation["rejected"]},
        "message": ("Evaluation compares stored predictions with synthetic ground-truth labels."
                    if not missing else f"Evaluation needs: {', '.join(missing)}."),
        "data_note": DATA_NOTE,
    }


def summary(db: Session, ctx: ComparisonContext, view: str, threshold: float, bank_id: str | None) -> dict:
    require_bank(ctx, bank_id)
    data = load(db, ctx)
    part, pop = population(data, view, bank_id)
    result = view_result(part, view, threshold, ranking=True)
    rings = ring_view(data, view, threshold, bank_id)
    return {"scope": scope(data), "evaluation_scope": _scope_name(bank_id), "bank_id": bank_id,
            "threshold": threshold, "operational_threshold": threshold_or_default(None),
            "population": pop, **result, "rings": rings.summary,
            "data_note": DATA_NOTE, "threshold_note": THRESHOLD_NOTE}


def confusion_matrix(db: Session, ctx: ComparisonContext, view: str, threshold: float, bank_id: str | None) -> dict:
    require_bank(ctx, bank_id)
    data = load(db, ctx)
    part, pop = population(data, view, bank_id)
    r = view_result(part, view, threshold)
    c = r["confusion_matrix"]
    return {
        "scope": scope(data), "visibility_mode": view, "bank_id": bank_id, "threshold": threshold,
        "population": pop, "flagged_accounts": r["flagged_accounts"], "confusion_matrix": c,
        "matrix": {"labels": ["legitimate", "mule"], "rows": "actual", "columns": "predicted",
                   "values": [[c["true_negatives"], c["false_positives"]],
                              [c["false_negatives"], c["true_positives"]]]},
        "total_matches_population": sum(c.values()) == pop["evaluated_accounts"],
        "data_note": DATA_NOTE,
    }


def at_threshold(db: Session, ctx: ComparisonContext, view: str, threshold: float, bank_id: str | None) -> dict:
    require_bank(ctx, bank_id)
    data = load(db, ctx)
    part, pop = population(data, view, bank_id)
    r = view_result(part, view, threshold)
    rings = ring_view(data, view, threshold, bank_id).summary
    return {"scope": scope(data), "bank_id": bank_id, "threshold": threshold,
            "operational_threshold": threshold_or_default(None), "evaluated_accounts": pop["evaluated_accounts"],
            "actual_mules": pop["actual_mules"], **r, "rings": rings, "threshold_note": THRESHOLD_NOTE}


def threshold_sweep(db: Session, ctx: ComparisonContext, view: str, step: float, bank_id: str | None) -> dict:
    require_bank(ctx, bank_id)
    data = load(db, ctx)

    def compute():
        part, pop = population(data, view, bank_id)
        rv = ring_view(data, view, 0.0, bank_id)
        grid = threshold_grid(step)
        rows = sweep(part["is_mule"].to_numpy(dtype=bool), part[f"{VIEWS[view]}score"].to_numpy(dtype=float),
                     grid, rv.ring_max, rv.ring_min)
        return pop, rows, len(rv.ring_max)

    pop, rows, rings = comparison_cache.get_or_compute(
        ("evaluation-sweep", *data.ctx.key, data.fingerprint, view, bank_id, step), compute)
    return {"scope": scope(data), "visibility_mode": view, "bank_id": bank_id, "step": step,
            "default_threshold": threshold_or_default(None), "population": pop,
            "rings_evaluated": rings, "thresholds": rows, "data_note": DATA_NOTE}


# ---------------------------------------------------------------- validation and thresholds
def _scores_of_simulation(db: Session, simulation: Simulation, batch, view: str) -> pd.DataFrame | None:
    runs = list(db.scalars(select(DetectionRun).where(DetectionRun.batch_id == batch.batch_id,
                                                      DetectionRun.status == "completed")))
    if view == "shared":
        run_bank = {r.run_id: None for r in runs if r.scope_key == "shared"}
    else:
        run_bank = {r.run_id: r.bank_id for r in runs if r.visibility_mode == "single_bank"}
    if not run_bank:
        return None
    scores = pd.DataFrame(db.execute(
        select(AccountRiskScore.run_id, AccountRiskScore.account_id, AccountRiskScore.bank_id,
               AccountRiskScore.combined_score).where(AccountRiskScore.run_id.in_(list(run_bank)))).all(),
        columns=["run_id", "account_id", "bank_id", "score"])
    if view != "shared":
        scores = scores[scores["bank_id"] == scores["run_id"].map(run_bank)]
    scores = scores[~scores["account_id"].duplicated(keep=False)].set_index("account_id")
    labels = gt.aggregate_labels(gt.load_rows(db, simulation.simulation_id))
    labels = labels[labels["consistent"]]
    return scores[["score"]].join(labels[["is_mule"]], how="inner")


def find_validation(db: Session, ctx: ComparisonContext, view: str, simulation_id: str | None = None) -> dict:
    """An independent simulation for selecting thresholds: different simulation, different
    seed (no shared data), same detection configuration version, completed results."""
    active = ctx.simulation
    rejected = []
    if simulation_id is not None:
        sims = list(db.scalars(select(Simulation).where(Simulation.simulation_id == simulation_id)))
        if not sims:
            raise AppError(404, "simulation_not_found", f"Simulation {simulation_id!r} not found")
    else:
        sims = list(db.scalars(select(Simulation).where(Simulation.simulation_id != active.simulation_id)
                               .order_by(Simulation.created_at.desc())))
    for sim in sims:
        reasons = []
        if sim.simulation_id == active.simulation_id:
            reasons.append("is the simulation being evaluated (validation and test must not overlap)")
        elif sim.seed == active.seed:
            reasons.append("uses the same seed as the evaluated simulation, so its data may overlap")
        batch = current_batch(db, sim.simulation_id)
        if batch is None or batch.status != "completed":
            reasons.append("has no completed detection results")
        elif ctx.shared_run is not None and batch.configuration_version != ctx.shared_run.configuration_version:
            reasons.append("was scored with a different detection configuration version")
        frame = None if reasons else _scores_of_simulation(db, sim, batch, view)
        if not reasons and (frame is None or frame.empty or frame["is_mule"].nunique() < 2):
            reasons.append("has no usable labelled predictions for this view")
        if reasons:
            rejected.append({"simulation_id": sim.simulation_id, "reasons": reasons})
            continue
        return {"simulation": sim, "batch": batch, "frame": frame, "rejected": rejected}
    return {"simulation": None, "batch": None, "frame": None, "rejected": rejected}


def optimal_threshold(db: Session, ctx: ComparisonContext, view: str, *, min_precision: float, min_recall: float,
                      fp_cost: float, fn_cost: float, step: float, validation_simulation_id: str | None) -> dict:
    data = load(db, ctx)
    part, pop = population(data, view, None)
    y_test = part["is_mule"].to_numpy(dtype=bool)
    s_test = part[f"{VIEWS[view]}score"].to_numpy(dtype=float)
    grid = threshold_grid(step)
    rv = ring_view(data, view, 0.0)
    test_rows = {r["threshold"]: r for r in sweep(y_test, s_test, grid, rv.ring_max, rv.ring_min)}

    validation = find_validation(db, ctx, view, validation_simulation_id)
    if validation_simulation_id is not None and validation["simulation"] is None:
        raise AppError(409, "validation_simulation_incompatible",
                       "The requested validation simulation cannot be used.", {"rejected": validation["rejected"]})
    if validation["simulation"] is not None:
        vf = validation["frame"]
        selection = sweep(vf["is_mule"].to_numpy(dtype=bool), vf["score"].to_numpy(dtype=float), grid)
        method = "independent_validation"
        method_note = ("Thresholds were chosen on a separate validation simulation (different seed, same "
                       "detection configuration). Test metrics come from the evaluated simulation, which "
                       "played no part in the choice.")
    else:
        selection = list(test_rows.values())
        method = "exploratory_in_sample"
        method_note = ("No independent validation simulation is available, so thresholds were chosen on the "
                       "same labelled data they are reported on. These figures are optimistic in-sample "
                       "results, not unbiased performance estimates.")
    default = threshold_or_default(None)
    default_row = sweep(y_test, s_test, np.array([default]), rv.ring_max, rv.ring_min)[0]
    picks = candidates(selection, min_precision=min_precision, min_recall=min_recall,
                       fp_cost=fp_cost, fn_cost=fn_cost)
    for p in picks:
        test = test_rows.get(p["threshold"]) if p["threshold"] is not None else None
        p["test_metrics"] = test
        p["comparison_with_default"] = None if test is None else {
            "precision_change_pp": percentage_points(default_row["precision"], test["precision"]),
            "recall_change_pp": percentage_points(default_row["recall"], test["recall"]),
            "f1_score_change_pp": percentage_points(default_row["f1_score"], test["f1_score"]),
            "flagged_change": test["flagged_accounts"] - default_row["flagged_accounts"],
            "false_positive_change": test["false_positives"] - default_row["false_positives"],
            "false_negative_change": test["false_negatives"] - default_row["false_negatives"],
        }
    vsim = validation["simulation"]
    return {
        "scope": scope(data), "visibility_mode": view, "methodology": method, "methodology_note": method_note,
        "validation": None if vsim is None else {
            "simulation_id": vsim.simulation_id, "seed": vsim.seed, "batch_id": validation["batch"].batch_id,
            "evaluated_accounts": len(validation["frame"]), "actual_mules": int(validation["frame"]["is_mule"].sum())},
        "validation_candidates_rejected": validation["rejected"],
        "test_population": pop,
        "parameters": {"min_precision": min_precision, "min_recall": min_recall, "fp_cost": fp_cost,
                       "fn_cost": fn_cost, "step": step},
        "default_threshold": default, "default_threshold_metrics": default_row,
        "candidates": picks, "applied": False,
        "limitations": [
            "Candidates are suggestions; the operational threshold is not changed.",
            "Labels are synthetic and the generator's parameters are invented, so the best threshold here "
            "may not transfer to real data.",
            "Cost weights are inputs chosen by the user, not measured costs.",
        ],
        "data_note": DATA_NOTE,
    }


# ---------------------------------------------------------------- cross-view
def comparison(db: Session, ctx: ComparisonContext, threshold: float, bank_id: str | None) -> dict:
    require_bank(ctx, bank_id)
    data = load(db, ctx)
    part, pop = population(data, "both", bank_id)
    y = part["is_mule"].to_numpy(dtype=bool)
    single = view_result(part, "single_bank", threshold, ranking=True)
    shared = view_result(part, "shared", threshold, ranking=True)
    rs = ring_view(data, "single_bank", threshold, bank_id, pop_view="both")
    rh = ring_view(data, "shared", threshold, bank_id, pop_view="both")
    trans = account_transitions(y, part["sb_score"].to_numpy() >= threshold, part["sh_score"].to_numpy() >= threshold)
    diff = differences(single, shared, trans, rs.summary, rh.summary, ring_moves(rs.per_ring, rh.per_ring))
    diff["roc_auc_change"] = _delta(single["ranking"]["roc_auc"], shared["ranking"]["roc_auc"])
    diff["average_precision_change"] = _delta(single["ranking"]["average_precision"],
                                              shared["ranking"]["average_precision"])
    return {"scope": scope(data), "evaluation_scope": _scope_name(bank_id), "bank_id": bank_id,
            "threshold": threshold, "population": pop, "single_bank": single, "shared": shared,
            "rings": {"single_bank": rs.summary, "shared": rh.summary}, "differences": diff,
            "interpretation_note": ("Differences are shared view minus single-bank baseline on the same accounts; "
                                    "ratio differences are percentage points. Negative values mean the shared "
                                    "view did worse on that measure."),
            "data_note": DATA_NOTE}


def _delta(a, b):
    return None if a is None or b is None else round(b - a, 6)


def false_positives(db: Session, ctx: ComparisonContext, threshold: float, bank_id: str | None, top: int) -> dict:
    require_bank(ctx, bank_id)
    data = load(db, ctx)
    part, pop = population(data, "both", bank_id)
    legit = part[~part["is_mule"]]
    groups = [(t, name, legit[legit["account_type"] == t]) for t, name in ACCOUNT_TYPES]
    groups.append(("all_legitimate", "All legitimate accounts", legit))
    items = []
    for account_type, name, g in groups:
        row = {"account_type": account_type, "label": name, "legitimate_accounts": len(g)}
        for view, prefix in VIEWS.items():
            s = g[f"{prefix}score"].to_numpy(dtype=float)
            flagged = s >= threshold
            codes: dict[str, int] = {}
            for reasons in g.loc[flagged, f"{prefix}reasons"]:
                for code in reasons:
                    codes[code] = codes.get(code, 0) + 1
            n_fp = int(flagged.sum())
            top_codes = sorted(codes.items(), key=lambda kv: (-kv[1], kv[0]))[:top]
            row[view] = {
                "correctly_unflagged": len(g) - n_fp,
                "incorrectly_flagged": n_fp,
                "false_positive_rate": clean(n_fp / len(g)) if len(g) else None,
                "average_risk_score": clean(s.mean(), 2) if len(g) else None,
                "median_risk_score": clean(np.median(s), 2) if len(g) else None,
                "top_reason_codes": [{"code": c, "false_positives": n, "share": clean(n / n_fp)}
                                     for c, n in top_codes],
            }
        row["false_positive_change"] = row["shared"]["incorrectly_flagged"] - row["single_bank"]["incorrectly_flagged"]
        row["false_positive_rate_change_pp"] = percentage_points(row["single_bank"]["false_positive_rate"],
                                                                 row["shared"]["false_positive_rate"])
        items.append(row)
    return {"scope": scope(data), "bank_id": bank_id, "threshold": threshold,
            "evaluated_legitimate_accounts": len(legit), "population": pop, "items": items,
            "note": ("Mule accounts are excluded: these are legitimate accounts only. Synthetic mules always look "
                     "like ordinary individual accounts, so merchant, payroll and remittance rows measure how "
                     "often legitimate high-volume behaviour is mistaken for mule activity."),
            "data_note": DATA_NOTE}


def patterns(db: Session, ctx: ComparisonContext, threshold: float, bank_id: str | None) -> dict:
    require_bank(ctx, bank_id)
    data = load(db, ctx)
    part, pop = population(data, "both", bank_id)
    mules = part[part["is_mule"]]
    items = pattern_performance(mules, threshold, VIEWS)
    return {"scope": scope(data), "bank_id": bank_id, "threshold": threshold,
            "actual_mules": len(mules),
            "accounts_in_multiple_patterns": int((mules["patterns"].map(len) > 1).sum()),
            "items": items,
            "note": ("Recall per pattern counts an account as detected when it is flagged, whatever reason "
                     "codes it has. pattern_reason_rate shows how often a flagged participant's reasons name "
                     "this pattern. Accounts in several patterns appear under each of them."),
            "data_note": DATA_NOTE}


def rings(db: Session, ctx: ComparisonContext, threshold: float, bank_id: str | None) -> dict:
    require_bank(ctx, bank_id)
    data = load(db, ctx)
    rs = ring_view(data, "single_bank", threshold, bank_id, pop_view="both")
    rh = ring_view(data, "shared", threshold, bank_id, pop_view="both")
    table = data.rings if bank_id is None else data.rings[[bank_id in b for b in data.rings["banks"]]]
    items = []
    for ring_id, row in table.iterrows():
        items.append({"planted_ring": ring_id, "pattern": row["pattern"], "member_count": len(row["members"]),
                      "bank_count": len(row["banks"]), "bank_ids": row["banks"],
                      "single_bank": rs.per_ring[ring_id], "shared": rh.per_ring[ring_id]})
    return {"scope": scope(data), "bank_id": bank_id, "threshold": threshold,
            "summary": {"single_bank": rs.summary, "shared": rh.summary},
            "differences": ring_moves(rs.per_ring, rh.per_ring),
            "matching_method": {
                "structural_match": (f"one-to-one (Hungarian) match between a planted ring and a detected "
                                     f"suspicious cluster with Jaccard >= {MIN_JACCARD}"),
                "identified_together": (f"at least 2 members and at least {TOGETHER_SHARE:.0%} of the ring are "
                                        "high-scoring members of one detected suspicious cluster"),
                "single_bank_view": ("each bank's clusters are separate candidates; memberships are never merged "
                                     "across banks"),
                "cluster_membership": "high-scoring (>= 50) members of clusters marked suspicious in Phase 2",
                "threshold_dependence": "member flags depend on the threshold; structural results do not",
            },
            "items": items,
            "note": ("Planted rings are the generator's ground truth. A detected suspicious cluster is not a "
                     "verified ring unless it matches one here."),
            "data_note": DATA_NOTE}


def curves(db: Session, ctx: ComparisonContext, bank_id: str | None) -> dict:
    require_bank(ctx, bank_id)
    data = load(db, ctx)

    def compute():
        part, pop = population(data, "both", bank_id)
        y = part["is_mule"].to_numpy(dtype=bool)
        out = {}
        for view, prefix in VIEWS.items():
            s = part[f"{prefix}score"].to_numpy(dtype=float)
            r, undefined = ranking_metrics(y, s)
            out[view] = {"roc_auc": r["roc_auc"], "average_precision": r["average_precision"],
                         "roc_curve": roc_points(y, s), "precision_recall_curve": pr_points(y, s),
                         "undefined_metrics": undefined}
        return pop, out

    pop, views = comparison_cache.get_or_compute(
        ("evaluation-curves", *data.ctx.key, data.fingerprint, bank_id), compute)
    prevalence = pop["actual_mules"] / pop["evaluated_accounts"] if pop["evaluated_accounts"] else None
    return {"scope": scope(data), "bank_id": bank_id, "population": pop,
            "positive_prevalence": clean(prevalence),
            "precision_recall_baseline": clean(prevalence),
            "roc_baseline": "the diagonal (true positive rate = false positive rate)",
            **views,
            "note": "Curves use continuous combined risk scores, not thresholded flags.",
            "data_note": DATA_NOTE}


def banks(db: Session, ctx: ComparisonContext, threshold: float, bank_id: str | None) -> dict:
    require_bank(ctx, bank_id)
    data = load(db, ctx)
    names = dict(ctx.banks)
    items = []
    for b in [bank_id] if bank_id else ctx.bank_ids:
        part, pop = population(data, "both", b)
        single = view_result(part, "single_bank", threshold)
        shared = view_result(part, "shared", threshold)
        items.append({
            "bank_id": b, "bank_name": names[b],
            "single_bank_run_id": ctx.bank_runs[b].run_id if b in ctx.bank_runs else None,
            "eligible_accounts": pop["evaluated_accounts"], "actual_mules": pop["actual_mules"],
            "legitimate_accounts": pop["legitimate_accounts"], "excluded_accounts": pop["excluded_total"],
            "single_bank": single, "shared": shared,
            "precision_change_pp": percentage_points(single["metrics"]["precision"], shared["metrics"]["precision"]),
            "recall_change_pp": percentage_points(single["metrics"]["recall"], shared["metrics"]["recall"]),
            "f1_score_change_pp": percentage_points(single["metrics"]["f1_score"], shared["metrics"]["f1_score"]),
        })
    return {"scope": scope(data), "threshold": threshold, "items": items,
            "note": "Each bank row uses that bank's own accounts in both views.", "data_note": DATA_NOTE}


# ---------------------------------------------------------------- other pages
EMPTY_OVERVIEW = {"precision": None, "recall": None, "f1_score": None, "false_positive_count": None,
                  "false_negative_count": None, "rings_detected": None, "rings_missed": None,
                  "verified_rings_detected": None, "verified_rings_missed": None, "planted_rings": None,
                  "evaluation_available": False}


def overview_fields(db: Session, threshold: float) -> dict:
    """Shared-view evaluation at the operational threshold, or nulls when unavailable."""
    try:
        ctx = resolve(db)
        data = load(db, ctx)
    except AppError:
        return dict(EMPTY_OVERVIEW)
    part, _ = population(data, "shared", None)
    r = view_result(part, "shared", threshold)
    rings = ring_view(data, "shared", threshold).summary
    return {"precision": r["metrics"]["precision"], "recall": r["metrics"]["recall"],
            "f1_score": r["metrics"]["f1_score"],
            "false_positive_count": r["confusion_matrix"]["false_positives"],
            "false_negative_count": r["confusion_matrix"]["false_negatives"],
            "rings_detected": rings["rings_with_flagged_member"], "rings_missed": rings["missed"],
            "verified_rings_detected": rings["structurally_matched"],
            "verified_rings_missed": rings["planted_rings"] - rings["structurally_matched"],
            "planted_rings": rings["planted_rings"], "evaluation_available": True}


def comparison_fields(db: Session, ctx: ComparisonContext, threshold: float, bank_id: str | None) -> dict:
    """Aggregate evaluation figures for the cross-bank comparison summary (no per-account labels)."""
    try:
        data = load(db, ctx)
    except AppError:
        return {"verified_additional_detections": None, "evaluation": None}
    part, _ = population(data, "both", bank_id)
    y = part["is_mule"].to_numpy(dtype=bool)
    trans = account_transitions(y, part["sb_score"].to_numpy() >= threshold, part["sh_score"].to_numpy() >= threshold)
    block = {}
    for view in VIEWS:
        r = view_result(part, view, threshold)
        rv = ring_view(data, view, threshold, bank_id, pop_view="both").summary
        block[view] = {"precision": r["metrics"]["precision"], "recall": r["metrics"]["recall"],
                       "f1_score": r["metrics"]["f1_score"],
                       "false_positive_count": r["confusion_matrix"]["false_positives"],
                       "false_negative_count": r["confusion_matrix"]["false_negatives"],
                       "verified_rings_detected": rv["structurally_matched"],
                       "verified_rings_missed": rv["planted_rings"] - rv["structurally_matched"],
                       "rings_with_flagged_member": rv["rings_with_flagged_member"]}
    return {"verified_additional_detections": trans["additional_mules_detected"],
            "evaluation": {**block, "previously_detected_mules_missed": trans["previously_detected_mules_missed"],
                           "evaluated_accounts": len(part), "label_version": data.fingerprint}}

