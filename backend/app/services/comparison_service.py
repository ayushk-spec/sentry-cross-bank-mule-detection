"""Cross-bank comparison: each account's own-bank result versus its shared-view result.

Everything is read from stored detection results (see comparison_context.py). Results
that only depend on the compared runs are cached; the threshold is applied per request.
More flagged accounts does not mean better detection: whether flags are correct needs
ground truth, which only the evaluation phase may use.
"""

import math

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.database.models import AccountReason, AccountRiskScore, DetectedCluster, Transaction
from app.services import cluster_comparison, comparison_cache, comparison_explanations
from app.services.comparison_context import (
    RISK_LEVELS,
    STATUSES,
    ComparisonContext,
    comparison_table,
    require_bank,
    run_status,
    with_status,
)
from app.services.network_comparison import (
    compare_neighbourhoods,
    edge_id,
    edge_status,
    node_status,
    simulation_graph,
)

EVALUATION_NOTE = ("Comparison statuses and scores never use ground truth. The evaluation block and "
                   "verified_additional_detections are aggregate figures from the evaluation module, which "
                   "checks flags against synthetic ground-truth labels; they are null when evaluation is "
                   "unavailable. A higher flag count alone is not evidence of better detection.")


def _f(v):
    if v is None:
        return None
    try:
        return None if math.isnan(float(v)) else round(float(v), 2)
    except (TypeError, ValueError):
        return None


def _s(v):
    return v if isinstance(v, str) else None


def _scope(ctx: ComparisonContext) -> dict:
    return {
        "simulation_id": ctx.simulation.simulation_id,
        "batch_id": ctx.batch.batch_id if ctx.batch else None,
        "shared_run_id": ctx.shared_run.run_id if ctx.shared_run else None,
        "single_bank_run_ids": {b: r.run_id for b, r in sorted(ctx.bank_runs.items())},
        "analysis_timestamp": ctx.shared_run.analysis_timestamp if ctx.shared_run else None,
        "configuration_version": ctx.shared_run.configuration_version if ctx.shared_run else None,
        "readiness": ctx.readiness,
    }


# ---------------------------------------------------------------- status
def status(db: Session, ctx: ComparisonContext, threshold: float) -> dict:
    newer = bool(ctx.latest and ctx.batch and ctx.latest.batch_id != ctx.batch.batch_id
                 and ctx.latest.status in ("queued", "running"))
    runs = run_status(db, ctx)
    eligibility = []
    if ctx.available:
        t = comparison_table(db, ctx)
        for b in ctx.bank_ids:
            part = t[t["bank_id"] == b]
            eligibility.append({"bank_id": b, "accounts": int(len(part)),
                                "scored_in_bank_view": int(part["sb_present"].sum()),
                                "scored_in_shared_view": int(part["sh_present"].sum())})
    return {
        "comparison_available": ctx.available,
        "readiness": ctx.readiness,
        "simulation_id": ctx.simulation.simulation_id,
        "detection_status": ctx.latest.status if ctx.latest else "not_run",
        "results_batch_id": ctx.batch.batch_id if ctx.batch else None,
        "newer_detection_in_progress": newer,
        "threshold": threshold,
        "shared_run": runs[0],
        "bank_runs": runs[1:],
        "missing_runs": ctx.missing_runs,
        "incompatible_runs": ctx.incompatible_runs,
        "compatibility_checks": {
            "same_simulation": ctx.shared_run is not None,
            "same_analysis_timestamp": not any("analysis timestamp" in r for i in ctx.incompatible_runs for r in i["reasons"]),
            "same_configuration_version": not any("configuration" in r for i in ctx.incompatible_runs for r in i["reasons"]),
            "same_threshold": True,  # applied identically to both views at read time
            "all_runs_completed": ctx.readiness == "ready",
        },
        "eligibility": eligibility,
        "message": {
            "ready": "All single-bank runs and the shared run are compatible.",
            "partial": "Some single-bank runs are missing or incompatible; their accounts are INSUFFICIENT_DATA.",
            "detection_running": "Detection is running for the active simulation; try again when it completes.",
            "detection_failed": "The last detection run failed and no earlier results exist; start a new run.",
            "not_run": "Detection has not run for the active simulation yet.",
            "unavailable": "The shared-view run is missing or incompatible.",
        }[ctx.readiness],
    }


# ---------------------------------------------------------------- transactions per bank
def _bank_transactions(db: Session, simulation_id: str) -> dict:
    def compute():
        rows = db.execute(
            select(Transaction.sender_bank_id, Transaction.receiver_bank_id, func.count())
            .where(Transaction.simulation_id == simulation_id)
            .group_by(Transaction.sender_bank_id, Transaction.receiver_bank_id)
        ).all()
        per: dict[str, dict] = {}
        total = cross = 0
        for sb, rb, n in rows:
            total += n
            cross += n if sb != rb else 0
            for b in {sb, rb}:  # a set: an internal transfer counts once for its bank
                d = per.setdefault(b, {"transactions": 0, "cross_bank_transactions": 0, "connected_banks": set()})
                d["transactions"] += n
                if sb != rb:
                    d["cross_bank_transactions"] += n
                    d["connected_banks"].add(rb if b == sb else sb)
        return {"total": total, "cross_bank": cross, "per_bank": per}

    return comparison_cache.get_or_compute(("bank_tx", simulation_id), compute)


# ---------------------------------------------------------------- summary
def _population_stats(t: pd.DataFrame) -> dict:
    comp = t[t["comparable"]]
    counts = {s: int((t["status"] == s).sum()) for s in STATUSES}
    single_flagged = int(comp["sb_flagged"].sum())
    shared_flagged = int(comp["sh_flagged"].sum())
    return {
        "eligible_accounts": int(len(t)),
        "compared_accounts": int(len(comp)),
        "insufficient_data_accounts": counts["INSUFFICIENT_DATA"],
        "single_bank_flagged": single_flagged,
        "shared_flagged": shared_flagged,
        "newly_flagged": counts["NEWLY_FLAGGED"],
        "flagged_in_both": counts["FLAGGED_IN_BOTH"],
        "no_longer_flagged": counts["NO_LONGER_FLAGGED"],
        "unflagged_in_both": counts["UNFLAGGED_IN_BOTH"],
        "net_flagged_change": shared_flagged - single_flagged,
        "average_single_bank_risk": _f(comp["sb_combined_score"].mean()) if len(comp) else None,
        "average_shared_risk": _f(comp["sh_combined_score"].mean()) if len(comp) else None,
        "average_risk_delta": _f(comp["risk_delta"].mean()) if len(comp) else None,
        "average_behaviour_delta": _f(comp["behaviour_delta"].mean()) if len(comp) else None,
        "average_graph_delta": _f(comp["graph_delta"].mean()) if len(comp) else None,
        "accounts_with_higher_risk": int((comp["risk_delta"] > 0).sum()),
        "accounts_with_lower_risk": int((comp["risk_delta"] < 0).sum()),
        "accounts_with_unchanged_risk": int((comp["risk_delta"] == 0).sum()),
    }


def _evaluation_fields(db: Session, ctx: ComparisonContext, threshold: float, bank_id: str | None) -> dict:
    """Aggregate evaluation figures, computed by the evaluation service (the only reader of labels)."""
    from app.services import evaluation_service  # noqa: PLC0415 (avoids an import cycle)

    return evaluation_service.comparison_fields(db, ctx, threshold, bank_id)


def summary(db: Session, ctx: ComparisonContext, threshold: float, bank_id: str | None) -> dict:
    require_bank(ctx, bank_id)
    t = with_status(comparison_table(db, ctx), threshold)
    if bank_id:
        t = t[t["bank_id"] == bank_id]
    comp = t[t["comparable"]]
    transitions = {lvl: {l2: 0 for l2 in RISK_LEVELS} for lvl in RISK_LEVELS}
    for (a, b), n in comp.groupby(["sb_risk_level", "sh_risk_level"]).size().items():
        transitions[a][b] = int(n)
    tx = _bank_transactions(db, ctx.simulation.simulation_id)
    if bank_id:
        d = tx["per_bank"].get(bank_id, {"transactions": 0, "cross_bank_transactions": 0})
        transactions = {"visible_to_bank": d["transactions"], "cross_bank_touching_bank": d["cross_bank_transactions"],
                        "simulation_total": tx["total"]}
    else:
        transactions = {"simulation_total": tx["total"], "cross_bank_total": tx["cross_bank"]}
    return {
        "scope": _scope(ctx),
        "comparison_scope": "selected_bank" if bank_id else "global",
        "bank_id": bank_id,
        "threshold": threshold,
        **_population_stats(t),
        "risk_level_transitions": transitions,
        "connections": {
            "average_single_bank_reach_2hop": _f(comp["single_bank_reach_2hop"].mean()) if len(comp) else None,
            "average_shared_reach_2hop": _f(comp["shared_reach_2hop"].mean()) if len(comp) else None,
            "accounts_with_additional_reach": int((comp["additional_reach_2hop"] > 0).sum()),
        },
        "clusters": cluster_comparison.cluster_counts(db, ctx, bank_id),
        "transactions": transactions,
        **_evaluation_fields(db, ctx, threshold, bank_id),
        "evaluation_note": EVALUATION_NOTE,
    }


# ---------------------------------------------------------------- account rows
def _view_block(r, prefix: str) -> dict:
    present = bool(r[f"{prefix}present"])
    return {
        "available": present,
        "behaviour_score": _f(r[f"{prefix}behaviour_score"]) if present else None,
        "graph_score": _f(r[f"{prefix}graph_score"]) if present else None,
        "anomaly_score": _f(r[f"{prefix}anomaly_score"]) if present else None,
        "combined_score": _f(r[f"{prefix}combined_score"]) if present else None,
        "risk_level": _s(r[f"{prefix}risk_level"]) if present else None,
        "flagged": bool(r[f"{prefix}flagged"]) if present else None,
        "cluster_id": _s(r[f"{prefix}cluster_id"]) if present else None,
        "primary_reason": _s(r[f"{prefix}primary_reason"]) if present else None,
        "reason_codes": sorted(r[f"{prefix}reasons"]) if present else [],
        "in_suspicious_cluster": bool(r[f"{prefix}in_suspicious_cluster"]) if present else None,
    }


def _row(account_id: str, r) -> dict:
    return {
        "account_id": account_id,
        "pseudonymous_id": r["pseudonymous_id"],
        "bank_id": r["bank_id"],
        "account_type": r["account_type"],
        "single_bank": _view_block(r, "sb_"),
        "shared": _view_block(r, "sh_"),
        "risk_delta": _f(r["risk_delta"]),
        "behaviour_delta": _f(r["behaviour_delta"]),
        "graph_delta": _f(r["graph_delta"]),
        "comparison_status": r["status"],
        "new_reason_codes": list(r["new_reasons"]),
        "removed_reason_codes": list(r["removed_reasons"]),
        "connections": {
            "direct_counterparties": int(r["shared_counterparties"]),
            "single_bank_reach_2hop": int(r["single_bank_reach_2hop"]),
            "shared_reach_2hop": int(r["shared_reach_2hop"]),
            "additional_reach_2hop": int(r["additional_reach_2hop"]),
        },
    }


SORTS = {
    "risk_delta_desc": (["risk_delta"], [False]),
    "risk_delta_asc": (["risk_delta"], [True]),
    "shared_score_desc": (["sh_combined_score"], [False]),
    "single_bank_score_desc": (["sb_combined_score"], [False]),
    "graph_delta_desc": (["graph_delta"], [False]),
    "account_id": ([], []),
}


def list_accounts(db: Session, ctx: ComparisonContext, *, threshold, bank_id, account_id, status, min_delta,
                  max_delta, risk_level, single_bank_risk_level, shared_flagged, single_bank_flagged,
                  sort, page, page_size) -> dict:
    require_bank(ctx, bank_id)
    t = with_status(comparison_table(db, ctx), threshold)
    if bank_id:
        t = t[t["bank_id"] == bank_id]
    if account_id:
        q = account_id.strip().lower()
        t = t[t.index.str.lower().str.contains(q, regex=False)
              | t["pseudonymous_id"].str.lower().str.contains(q, regex=False)]
    if status:
        t = t[t["status"] == status]
    if min_delta is not None:
        t = t[t["risk_delta"] >= min_delta]
    if max_delta is not None:
        t = t[t["risk_delta"] <= max_delta]
    if risk_level:
        t = t[t["sh_risk_level"] == risk_level]
    if single_bank_risk_level:
        t = t[t["sb_risk_level"] == single_bank_risk_level]
    if shared_flagged is not None:
        t = t[t["sh_flagged"] == shared_flagged]
    if single_bank_flagged is not None:
        t = t[t["sb_flagged"] == single_bank_flagged]
    cols, asc = SORTS[sort]
    t = t.assign(_id=t.index).sort_values(cols + ["_id"], ascending=asc + [True], na_position="last")
    total = len(t)
    page_rows = t.iloc[(page - 1) * page_size: page * page_size]
    return {
        "items": [_row(a, r) for a, r in page_rows.iterrows()],
        "total": total, "page": page, "page_size": page_size,
        "pages": math.ceil(total / page_size) if total else 0,
        "scope": _scope(ctx), "threshold": threshold,
    }


def _resolve_account(db: Session, ctx: ComparisonContext, ref: str) -> str:
    g = simulation_graph(db, ctx.simulation.simulation_id)
    if ref in g.index_of_account:
        return ref
    if ref in g.index_of:
        return g.account_ids[g.index_of[ref]]
    raise AppError(404, "account_not_found", f"Account {ref!r} not found in the active simulation")


def _cluster_info(db: Session, run_id, cluster_id, is_member: bool) -> dict | None:
    if not isinstance(run_id, str) or not isinstance(cluster_id, str):
        return None
    c = db.get(DetectedCluster, (run_id, cluster_id))
    if c is None:
        return None
    return {"cluster_id": c.cluster_id, "community_size": c.community_size, "suspicious_members": c.member_count,
            "is_suspicious": c.is_suspicious, "cluster_risk": c.cluster_risk, "is_member": is_member,
            "banks_among_suspicious_members": c.supporting_evidence.get("banks_among_suspicious_members")}


def _reasons(db: Session, run_id, account_id: str) -> list[dict]:
    if not isinstance(run_id, str):
        return []
    rows = db.scalars(
        select(AccountReason).where(AccountReason.run_id == run_id, AccountReason.account_id == account_id)
        .order_by(AccountReason.contribution.desc(), AccountReason.reason_code)
    ).all()
    return [{"code": r.reason_code, "title": r.title, "source": r.source_engine, "severity": r.severity,
             "strength": r.strength, "contribution": r.contribution, "is_primary": r.is_primary,
             "description": r.description, "evidence": r.evidence_json} for r in rows]


def account_detail(db: Session, ctx: ComparisonContext, ref: str, threshold: float) -> dict:
    account_id = _resolve_account(db, ctx, ref)
    t = with_status(comparison_table(db, ctx), threshold)
    r = t.loc[account_id]
    rows = {}
    for prefix in ("sb_", "sh_"):
        run_id = r[f"{prefix}run_id"]
        rows[prefix] = db.get(AccountRiskScore, (run_id, account_id)) if isinstance(run_id, str) else None
    sb, sh = rows["sb_"], rows["sh_"]
    explanation = comparison_explanations.explain(
        status=r["status"],
        single={k: getattr(sb, k) for k in ("behaviour_score", "graph_score", "anomaly_score", "combined_score")} if sb else {},
        shared={k: getattr(sh, k) for k in ("behaviour_score", "graph_score", "anomaly_score", "combined_score")} if sh else {},
        single_components=sb.component_scores if sb else {}, shared_components=sh.component_scores if sh else {},
        single_features=sb.feature_values if sb else {}, shared_features=sh.feature_values if sh else {},
        reach={k: int(r[k]) for k in ("single_bank_reach_2hop", "shared_reach_2hop", "single_bank_counterparties",
                                      "shared_counterparties")},
        single_reasons=set(r["sb_reasons"]), shared_reasons=set(r["sh_reasons"]),
        single_cluster=_cluster_info(db, r["sb_run_id"], r["sb_cluster_id"], bool(r["sb_in_suspicious_cluster"])),
        shared_cluster=_cluster_info(db, r["sh_run_id"], r["sh_cluster_id"], bool(r["sh_in_suspicious_cluster"])),
    )
    out = _row(account_id, r)
    out["single_bank"]["reasons"] = _reasons(db, r["sb_run_id"], account_id)
    out["shared"]["reasons"] = _reasons(db, r["sh_run_id"], account_id)
    out["single_bank"]["cluster"] = _cluster_info(db, r["sb_run_id"], r["sb_cluster_id"], bool(r["sb_in_suspicious_cluster"]))
    out["shared"]["cluster"] = _cluster_info(db, r["sh_run_id"], r["sh_cluster_id"], bool(r["sh_in_suspicious_cluster"]))
    out["single_bank"]["components"] = sb.component_scores if sb else None
    out["shared"]["components"] = sh.component_scores if sh else None
    return {**out, "scope": _scope(ctx), "threshold": threshold, "explanation": explanation}


# ---------------------------------------------------------------- network
def account_network(db: Session, ctx: ComparisonContext, ref: str, depth: int, max_nodes: int, max_edges: int,
                    threshold: float) -> dict:
    account_id = _resolve_account(db, ctx, ref)
    key = ("network", *ctx.key, account_id, depth, max_nodes, max_edges, float(threshold))
    return comparison_cache.get_or_compute(
        key, lambda: _account_network(db, ctx, account_id, depth, max_nodes, max_edges, threshold))


def _account_network(db, ctx, account_id, depth, max_nodes, max_edges, threshold) -> dict:
    g = simulation_graph(db, ctx.simulation.simulation_id)
    t = with_status(comparison_table(db, ctx), threshold)
    center = g.index_of_account[account_id]
    bank = g.banks[center]
    if bank not in ctx.bank_runs:
        raise AppError(409, "comparison_not_available",
                       f"No compatible single-bank run for {bank}; network comparison needs both views.")
    nc = compare_neighbourhoods(g, center, depth, max_nodes, max_edges)
    rows = t.reindex(g.account_ids[nc.right_nodes])

    left_nodes = []
    for n, hop in sorted(nc.left_hops.items(), key=lambda x: (x[1], g.node_ids[x[0]])):
        own = g.banks[n] == bank
        r = rows.loc[g.account_ids[n]]
        left_nodes.append({
            "id": g.node_ids[n],
            "account_id": g.account_ids[n] if own else None,
            "bank_id": g.banks[n],  # the counterparty bank is on the transfer record the bank holds
            "account_type": g.account_types[n] if own else None,
            "risk_score": _f(r["sb_combined_score"]) if own and r["sb_present"] else None,
            "risk_level": _s(r["sb_risk_level"]) if own and r["sb_present"] else None,
            "flagged": bool(r["sb_flagged"]) if own and r["sb_present"] else None,
            "cluster_id": _s(r["sb_cluster_id"]) if own and r["sb_present"] else None,
            "visibility_status": "own_account" if own else "external_counterparty",
            "hop": hop,
            "is_center": n == center,
        })
    left_ids = {g.node_ids[n] for n in nc.left_hops}

    right_nodes = []
    for n in nc.right_nodes:
        r = rows.loc[g.account_ids[n]]
        status_ = node_status(nc, n)
        right_nodes.append({
            "id": g.node_ids[n],
            "account_id": g.account_ids[n],
            "bank_id": g.banks[n],
            "account_type": g.account_types[n],
            "risk_score": _f(r["sh_combined_score"]) if r["sh_present"] else None,
            "risk_level": _s(r["sh_risk_level"]) if r["sh_present"] else None,
            "flagged": bool(r["sh_flagged"]) if r["sh_present"] else None,
            "cluster_id": _s(r["sh_cluster_id"]) if r["sh_present"] else None,
            "single_bank_risk_score": _f(r["sb_combined_score"]) if r["sb_present"] else None,
            "risk_delta": _f(r["risk_delta"]),
            "comparison_status": r["status"],
            "visibility_status": "own_bank" if g.banks[n] == bank else "other_bank",
            "node_status": status_,
            "hop": nc.shared_hops[n],
            "single_bank_hop": nc.single_hops.get(n),
            "is_center": n == center,
        })

    def edge(p, newly: bool | None, visibility: str | None) -> dict:
        s, d = g.src[p], g.dst[p]
        out = {
            "id": edge_id(g.node_ids[s], g.node_ids[d]), "source": g.node_ids[s], "target": g.node_ids[d],
            "transaction_count": int(g.transaction_count[p]), "total_amount": int(g.total_amount[p]),
            "cross_bank": bool(g.cross_bank[p]),
            "first_timestamp": pd.Timestamp(g.first_ts[p]).to_pydatetime(),
            "last_timestamp": pd.Timestamp(g.last_ts[p]).to_pydatetime(),
            "newly_visible": newly,
        }
        if visibility is not None:
            out["visibility"] = visibility
        return out

    visible = g.visible_mask(bank)
    left_set = set(nc.left_pairs)
    left_edges = [edge(p, False, None) for p in nc.left_pairs]
    right_edges = []
    for p in nc.right_pairs:
        vis = edge_status(nc, p, visible, left_set)
        right_edges.append(edge(p, vis in ("bank_visible_newly_linked", "shared_only"), vis))

    n_left_full, n_right_full = set(nc.single_hops), set(nc.shared_hops)
    banks_left = {g.banks[n] for n in n_left_full}
    banks_right = {g.banks[n] for n in n_right_full}
    new_by_hop: dict[int, int] = {}
    for n in n_right_full - n_left_full:
        new_by_hop[nc.shared_hops[n]] = new_by_hop.get(nc.shared_hops[n], 0) + 1
    closer = [n for n in n_left_full if nc.shared_hops[n] < nc.single_hops[n]]
    center_row = t.loc[account_id]
    return {
        "scope": _scope(ctx),
        "threshold": threshold,
        "account_id": account_id,
        "center_id": g.node_ids[center],
        "bank_id": bank,
        "depth": depth,
        "max_nodes": max_nodes,
        "max_edges": max_edges,
        "comparison_status": center_row["status"],
        "risk_delta": _f(center_row["risk_delta"]),
        "single_bank_graph": {
            "nodes": left_nodes, "edges": left_edges,
            "truncated": len(n_left_full) > len(left_nodes) or len(nc.single_pairs) > len(left_edges),
            "full_neighbourhood": {"nodes": len(n_left_full), "edges": len(nc.single_pairs)},
        },
        "shared_graph": {
            "nodes": right_nodes, "edges": right_edges,
            "truncated": nc.nodes_truncated or nc.edges_truncated,
            "full_neighbourhood": {"nodes": len(n_right_full), "edges": len(nc.shared_pairs)},
        },
        "differences": {
            "common_node_ids": sorted(left_ids),
            "new_node_ids": sorted(x["id"] for x in right_nodes if x["node_status"] == "new"),
            "limit_affected_node_ids": sorted(x["id"] for x in right_nodes if x["node_status"] == "limit_affected"),
            "common_edge_ids": sorted(e["id"] for e in left_edges),
            "new_edge_ids": sorted(e["id"] for e in right_edges if e["newly_visible"]),
            "limit_affected_edge_ids": sorted(e["id"] for e in right_edges if e.get("visibility") == "limit_affected"),
            "newly_visible_banks": sorted(banks_right - banks_left),
            "additional_connections": len(n_right_full - n_left_full),
            "additional_connections_shown": sum(x["node_status"] == "new" for x in right_nodes),
            "additional_edges": len(nc.shared_pairs - nc.single_pairs),
            "new_nodes_by_hop": {str(k): v for k, v in sorted(new_by_hop.items())},
            "closer_in_shared_view": len(closer),
            "neighbourhood_size_change": len(n_right_full) - len(n_left_full),
            "note": ("'new' compares full, untruncated neighbourhoods; items hidden only by the node or edge "
                     "limits are listed as limit_affected, never as new."),
        },
    }


# ---------------------------------------------------------------- banks
def banks(db: Session, ctx: ComparisonContext, threshold: float) -> dict:
    t = with_status(comparison_table(db, ctx), threshold)
    tx = _bank_transactions(db, ctx.simulation.simulation_id)
    items = []
    for bank_id, name in ctx.banks:
        part = t[t["bank_id"] == bank_id]
        stats = _population_stats(part)
        d = tx["per_bank"].get(bank_id, {"transactions": 0, "cross_bank_transactions": 0, "connected_banks": set()})
        run = ctx.bank_runs.get(bank_id)
        items.append({
            "bank_id": bank_id,
            "bank_name": name,
            "single_bank_run_id": run.run_id if run else None,
            **{k: stats[k] for k in ("eligible_accounts", "compared_accounts", "insufficient_data_accounts",
                                     "single_bank_flagged", "shared_flagged", "newly_flagged", "flagged_in_both",
                                     "no_longer_flagged", "net_flagged_change", "average_single_bank_risk",
                                     "average_shared_risk", "average_risk_delta")},
            "transactions_visible_to_bank": d["transactions"],
            "transactions_not_visible_to_bank": tx["total"] - d["transactions"],
            "cross_bank_transactions": d["cross_bank_transactions"],
            "connected_bank_count": len(d["connected_banks"]),
            "connected_banks": sorted(d["connected_banks"]),
            **cluster_comparison.cluster_counts(db, ctx, bank_id),
        })
    return {
        "scope": _scope(ctx), "threshold": threshold, "items": items,
        "totals": {"transactions": tx["total"], "cross_bank_transactions": tx["cross_bank"],
                   "note": "Totals count each transaction once; per-bank counts include every transfer the bank sees, "
                           "so a cross-bank transfer appears under both of its banks."},
    }


# ---------------------------------------------------------------- highlights
def highlights(db: Session, ctx: ComparisonContext, threshold: float) -> dict:
    t = with_status(comparison_table(db, ctx), threshold)
    comp = t[t["comparable"]].assign(_id=lambda x: x.index)
    items = []

    def account_item(kind, title, row_id, metric_name, metric_value, summary_text):
        r = t.loc[row_id]
        items.append({
            "type": kind, "title": title, "account_id": row_id, "pseudonymous_id": r["pseudonymous_id"],
            "bank_id": r["bank_id"], "cluster_id": None, "comparison_status": r["status"],
            "single_bank_score": _f(r["sb_combined_score"]), "shared_score": _f(r["sh_combined_score"]),
            "risk_delta": _f(r["risk_delta"]), "metric": metric_name, "value": metric_value, "summary": summary_text,
        })

    def pick(frame, col, ascending):
        frame = frame.sort_values([col, "_id"], ascending=[ascending, True])
        return frame.index[0] if len(frame) else None

    material = comparison_explanations.NO_CHANGE  # ignore changes below 1 point
    up = pick(comp[comp["graph_delta"] >= material], "graph_delta", False)
    if up is not None:
        v = _f(t.loc[up, "graph_delta"])
        account_item("largest_graph_score_increase", "Largest graph score increase", up, "graph_delta", v,
                     f"Graph score rose by {v} points once other banks' transfers were visible.")
    rise = pick(comp[comp["risk_delta"] >= material], "risk_delta", False)
    if rise is not None:
        v = _f(t.loc[rise, "risk_delta"])
        account_item("largest_risk_increase", "Largest combined risk increase", rise, "risk_delta", v,
                     f"Combined risk rose by {v} points in the shared view.")
    down = pick(comp[comp["risk_delta"] <= -material], "risk_delta", True)
    if down is not None:
        v = _f(t.loc[down, "risk_delta"])
        account_item("largest_risk_reduction", "Largest risk reduction", down, "risk_delta", v,
                     f"Combined risk fell by {-v} points with the additional network context.")
    reach = pick(comp[comp["additional_reach_2hop"] > 0], "additional_reach_2hop", False)
    if reach is not None:
        v = int(t.loc[reach, "additional_reach_2hop"])
        account_item("most_new_connections", "Most newly visible connections", reach, "additional_reach_2hop", v,
                     f"{v} more accounts within 2 hops are visible in the shared view.")
    newly = comp[comp["status"] == "NEWLY_FLAGGED"]
    nf = pick(newly, "sh_combined_score", False)
    if nf is not None:
        v = _f(t.loc[nf, "sh_combined_score"])
        account_item("newly_flagged", "Flagged only in the shared view", nf, "shared_score", v,
                     f"Below the threshold in its own bank's view, {v} in the shared view (threshold {threshold:g}).")
    data = cluster_comparison.cluster_data(db, ctx)
    shared_susp = [c for (s, _), c in data.stored.items() if s == "shared" and c.is_suspicious
                   and len(cluster_comparison.suspicious_banks(c)) >= 2]
    if shared_susp:
        c = sorted(shared_susp, key=lambda c: (-len(cluster_comparison.suspicious_banks(c)), -c.cluster_risk,
                                               c.cluster_id))[0]
        banks_ = cluster_comparison.suspicious_banks(c)
        items.append({
            "type": "multi_bank_suspicious_community", "title": "Suspicious community spanning several banks",
            "account_id": None, "pseudonymous_id": None, "bank_id": None, "cluster_id": c.cluster_id,
            "comparison_status": None, "single_bank_score": None, "shared_score": None, "risk_delta": None,
            "metric": "banks_among_suspicious_members", "value": len(banks_),
            "summary": (f"{c.cluster_id}: {c.member_count} high-scoring members across {len(banks_)} banks "
                        f"({', '.join(banks_)}). {cluster_comparison.LABEL}."),
        })
    return {"scope": _scope(ctx), "threshold": threshold, "items": items,
            "selection_note": "Chosen from detection scores only; no ground-truth labels are used."}
