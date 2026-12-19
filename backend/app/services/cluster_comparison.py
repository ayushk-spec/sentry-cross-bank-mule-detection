"""Cluster comparison between single-bank runs and the shared run.

Louvain community IDs are local to each run: CL-003 in BANK_A's run and CL-003 in the
shared run are unrelated. Communities are therefore matched only by account membership:

- membership = accounts scored in that run with that community ID (a bank's run scores
  only its own accounts, so a single-bank community holds only that bank's accounts);
- a single-bank group is identified as "BANK_A/CL-003";
- for shared community S and a group C of bank b, compare C with S's bank-b members:
  overlap = |S_b ∩ C|, Jaccard = |S_b ∩ C| / |S_b ∪ C|;
- a match is significant when Jaccard >= MATCH_JACCARD.

Merged: a shared community significantly matching two or more single-bank groups (they
were separate communities in the banks' own views). Fragmented: a single-bank group
significantly matching two or more shared communities.

A suspicious community is a detection finding, never a verified fraud ring.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.database.models import DetectedCluster
from app.services import comparison_cache
from app.services.comparison_context import ComparisonContext, comparison_table, with_status
from app.services.network_comparison import edge_id, simulation_graph

MATCH_JACCARD = 0.3
LABEL = "Detected cluster (not a verified fraud ring)"


def group_key(bank_id: str, cluster_id: str) -> str:
    return f"{bank_id}/{cluster_id}"


@dataclass
class ClusterMatch:
    shared_cluster_id: str
    group: str  # "BANK_A/CL-003"
    bank_id: str
    single_cluster_id: str
    overlap: int
    jaccard: float
    share_of_shared_bank_members: float
    share_of_single_group: float
    significant: bool


def match_memberships(shared: dict[str, str], single: dict[str, tuple[str, str]],
                      bank_of: dict[str, str], threshold: float = MATCH_JACCARD) -> list[ClusterMatch]:
    """shared: account -> shared community ID. single: account -> (bank_id, community ID)
    from the account's own bank run. bank_of: account -> bank_id."""
    shared_bank_part: dict[tuple[str, str], int] = {}
    for a, s in shared.items():
        k = (s, bank_of[a])
        shared_bank_part[k] = shared_bank_part.get(k, 0) + 1
    group_size: dict[tuple[str, str], int] = {}
    for bank_cid in single.values():
        group_size[bank_cid] = group_size.get(bank_cid, 0) + 1
    overlap: dict[tuple[str, tuple[str, str]], int] = {}
    for a, bank_cid in single.items():
        s = shared.get(a)
        if s is not None:
            overlap[(s, bank_cid)] = overlap.get((s, bank_cid), 0) + 1
    matches = []
    for (s, (bank, cid)), n in overlap.items():
        sb = shared_bank_part[(s, bank)]
        c = group_size[(bank, cid)]
        jac = n / (sb + c - n)
        matches.append(ClusterMatch(s, group_key(bank, cid), bank, cid, n, round(jac, 4),
                                    round(n / sb, 4), round(n / c, 4), jac >= threshold))
    matches.sort(key=lambda m: (m.shared_cluster_id, -m.jaccard, m.group))
    return matches


def merged_groups(matches: list[ClusterMatch], shared_cluster_id: str) -> list[str]:
    return [m.group for m in matches if m.shared_cluster_id == shared_cluster_id and m.significant]


def fragment_targets(matches: list[ClusterMatch], group: str) -> list[str]:
    return [m.shared_cluster_id for m in matches if m.group == group and m.significant]


# ---------------------------------------------------------------- stored data
@dataclass
class ClusterData:
    shared_membership: dict[str, str]
    single_membership: dict[str, tuple[str, str]]
    stored: dict[tuple[str, str], DetectedCluster]  # (scope "shared"/bank_id, cluster_id)
    matches: list[ClusterMatch]
    bridging: pd.DataFrame  # per shared community: internal and bridging pair counts


def _load(db: Session, ctx: ComparisonContext) -> ClusterData:
    table = comparison_table(db, ctx)
    bank_of = table["bank_id"].to_dict()
    shared = table["sh_cluster_id"].dropna().to_dict()
    single = {a: (b, c) for a, b, c in zip(table.index, table["bank_id"], table["sb_cluster_id"]) if isinstance(c, str)}
    run_scope = {ctx.shared_run.run_id: "shared", **{r.run_id: b for b, r in ctx.bank_runs.items()}}
    stored = {
        (run_scope[c.run_id], c.cluster_id): c
        for c in db.scalars(select(DetectedCluster).where(DetectedCluster.run_id.in_(list(run_scope))))
    }
    for c in stored.values():
        db.expunge(c)  # cached across requests: detach from this session
    matches = match_memberships(shared, single, bank_of)

    # Pairs inside each shared community; "bridging" pairs join members that sat in
    # different single-bank groups (different banks, or separate groups of one bank).
    g = simulation_graph(db, ctx.simulation.simulation_id)
    comm = pd.Series(g.account_ids).map(shared).to_numpy(dtype=object)
    grp = pd.Series(g.account_ids).map(lambda a: group_key(*single[a]) if a in single else None).to_numpy(dtype=object)
    s_comm, d_comm = comm[g.src], comm[g.dst]
    internal = (s_comm == d_comm) & pd.notna(s_comm)
    s_grp, d_grp = grp[g.src], grp[g.dst]
    known = pd.notna(s_grp) & pd.notna(d_grp)
    bridging = internal & known & (s_grp != d_grp)
    frame = pd.DataFrame({
        "cluster_id": s_comm[internal],
        "pairs": 1,
        "bridging": bridging[internal].astype(int),
        "bridging_value": np.where(bridging[internal], g.total_amount[internal], 0),
        "cross_bank": g.cross_bank[internal].astype(int),
    })
    per = frame.groupby("cluster_id").sum() if len(frame) else frame.set_index("cluster_id")
    return ClusterData(shared, single, stored, matches, per)


def cluster_data(db: Session, ctx: ComparisonContext) -> ClusterData:
    return comparison_cache.get_or_compute(("clusters", *ctx.key), lambda: _load(db, ctx))


def _shared_suspicious(data: ClusterData) -> list[DetectedCluster]:
    return sorted((c for (scope, _), c in data.stored.items() if scope == "shared" and c.is_suspicious),
                  key=lambda c: (-c.cluster_risk, c.cluster_id))


def _single_suspicious(data: ClusterData, bank_id: str | None = None) -> list[tuple[str, DetectedCluster]]:
    return sorted(((scope, c) for (scope, _), c in data.stored.items()
                   if scope != "shared" and c.is_suspicious and (bank_id is None or scope == bank_id)),
                  key=lambda x: (x[0], -x[1].cluster_risk, x[1].cluster_id))


def suspicious_banks(c: DetectedCluster) -> list[str]:
    return list(c.supporting_evidence.get("banks_among_suspicious_members") or [])


def cluster_counts(db: Session, ctx: ComparisonContext, bank_id: str | None = None) -> dict:
    data = cluster_data(db, ctx)
    shared = [c for c in _shared_suspicious(data) if bank_id is None or bank_id in suspicious_banks(c)]
    return {
        "single_bank_suspicious_clusters": len(_single_suspicious(data, bank_id)),
        "shared_suspicious_clusters": len(shared),
        "cross_bank_suspicious_clusters": sum(len(suspicious_banks(c)) >= 2 for c in shared),
    }


def _shared_item(data: ClusterData, c: DetectedCluster, t: pd.DataFrame) -> dict:
    members = t[t["sh_cluster_id"] == c.cluster_id]
    links = [m for m in data.matches if m.shared_cluster_id == c.cluster_id]
    stored_single = {group_key(s, cid): x for (s, cid), x in data.stored.items() if s != "shared"}
    related = []
    for m in links:
        sc = stored_single.get(m.group)
        related.append({
            "group": m.group, "bank_id": m.bank_id, "cluster_id": m.single_cluster_id,
            "overlap": m.overlap, "jaccard": m.jaccard,
            "share_of_shared_bank_members": m.share_of_shared_bank_members,
            "share_of_single_group": m.share_of_single_group, "significant": m.significant,
            "is_suspicious_in_bank_view": bool(sc and sc.is_suspicious),
        })
    groups = merged_groups(data.matches, c.cluster_id)
    in_susp_single = int(members["sb_in_suspicious_cluster"].sum())
    br = data.bridging.loc[c.cluster_id] if c.cluster_id in data.bridging.index else None
    banks_all = sorted(members["bank_id"].unique().tolist())
    s_banks = suspicious_banks(c)
    tags = []
    if len(s_banks) >= 2:
        tags.append("cross_bank")
    if len(groups) >= 2:
        tags.append("connects_separate_groups")
    if any(r["significant"] and r["is_suspicious_in_bank_view"] for r in related):
        tags.append("extends_single_bank_cluster")
    else:
        tags.append("new_in_shared_view")
    return {
        "cluster_id": c.cluster_id,
        "label": LABEL,
        "member_count": int(len(members)),
        "suspicious_member_count": c.member_count,
        "bank_count": len(banks_all),
        "bank_ids": banks_all,
        "suspicious_member_banks": s_banks,
        "internal_transaction_count": c.transaction_count,
        "total_transaction_volume": c.transaction_volume,
        "cluster_risk": c.cluster_risk,
        "flagged_account_count": int(members["sh_flagged"].sum()),
        "single_bank_flagged_count": int(members["sb_flagged"].sum()),
        "newly_flagged_count": int((members["status"] == "NEWLY_FLAGGED").sum()),
        "single_bank_groups": int(len({m.group for m in links})),
        "significant_single_bank_groups": groups,
        "merged": len(groups) >= 2,
        "related_single_bank_clusters": related,
        "membership_overlap": {
            "members_in_suspicious_single_bank_clusters": in_susp_single,
            "share_in_suspicious_single_bank_clusters": round(in_susp_single / len(members), 4) if len(members) else 0.0,
            "matched_members": int(sum(m.overlap for m in links)),
        },
        "newly_visible_connections": int(br["bridging"]) if br is not None else 0,
        "newly_visible_connection_value": int(br["bridging_value"]) if br is not None else 0,
        "internal_pairs": int(br["pairs"]) if br is not None else 0,
        "cross_bank_internal_pairs": int(br["cross_bank"]) if br is not None else 0,
        "comparison_tags": tags,
        "supporting_evidence": c.supporting_evidence,
    }


def _single_item(data: ClusterData, bank_id: str, c: DetectedCluster, t: pd.DataFrame) -> dict:
    g = group_key(bank_id, c.cluster_id)
    own = t[(t["bank_id"] == bank_id) & (t["sb_cluster_id"] == c.cluster_id)]
    links = [m for m in data.matches if m.group == g]
    targets = fragment_targets(data.matches, g)
    related = [{
        "cluster_id": m.shared_cluster_id, "overlap": m.overlap, "jaccard": m.jaccard,
        "share_of_single_group": m.share_of_single_group, "significant": m.significant,
        "is_suspicious_in_shared_view": bool(data.stored.get(("shared", m.shared_cluster_id))
                                             and data.stored[("shared", m.shared_cluster_id)].is_suspicious),
    } for m in sorted(links, key=lambda m: (-m.overlap, m.shared_cluster_id))]
    matched_susp = any(r["significant"] and r["is_suspicious_in_shared_view"] for r in related)
    status = "fragmented" if len(targets) >= 2 else "matched" if matched_susp else "not_suspicious_in_shared_view"
    return {
        "group": g, "bank_id": bank_id, "cluster_id": c.cluster_id, "label": LABEL,
        "own_member_count": int(len(own)),
        "community_size_in_bank_view": c.community_size,
        "suspicious_member_count": c.member_count,
        "cluster_risk": c.cluster_risk,
        "related_shared_clusters": related,
        "fragmented": len(targets) >= 2,
        "comparison_status": status,
        "supporting_evidence": c.supporting_evidence,
    }


def cluster_comparison(db: Session, ctx: ComparisonContext, threshold: float, bank_id: str | None) -> dict:
    data = cluster_data(db, ctx)
    t = with_status(comparison_table(db, ctx), threshold)
    shared = [_shared_item(data, c, t) for c in _shared_suspicious(data)
              if bank_id is None or bank_id in suspicious_banks(c)]
    single = [_single_item(data, b, c, t) for b, c in _single_suspicious(data, bank_id)]
    return {
        "summary": {
            "single_bank_suspicious_clusters": len(single),
            "shared_suspicious_clusters": len(shared),
            "cross_bank_suspicious_clusters": sum("cross_bank" in s["comparison_tags"] for s in shared),
            "merged_shared_clusters": sum(s["merged"] for s in shared),
            "new_in_shared_view": sum("new_in_shared_view" in s["comparison_tags"] for s in shared),
            "fragmented_single_bank_clusters": sum(s["fragmented"] for s in single),
            "matching_method": f"account-membership Jaccard per bank, significant at >= {MATCH_JACCARD}",
        },
        "shared_clusters": shared,
        "single_bank_clusters": single,
    }


def cluster_detail(db: Session, ctx: ComparisonContext, cluster_id: str, threshold: float, max_edges: int) -> dict:
    data = cluster_data(db, ctx)
    c = data.stored.get(("shared", cluster_id))
    if c is None:
        raise AppError(404, "cluster_not_found", f"Cluster {cluster_id!r} is not a stored shared-view cluster")
    t = with_status(comparison_table(db, ctx), threshold)
    item = _shared_item(data, c, t)
    members = t[t["sh_cluster_id"] == cluster_id].sort_values(["sh_combined_score"], ascending=False)
    g = simulation_graph(db, ctx.simulation.simulation_id)
    idx = np.array([g.index_of_account[a] for a in members.index], dtype=np.int64)
    in_cluster = np.zeros(g.n, dtype=bool)
    in_cluster[idx] = True
    pairs = np.flatnonzero(in_cluster[g.src] & in_cluster[g.dst])
    group = {a: group_key(*data.single_membership[a]) for a in members.index if a in data.single_membership}
    edges = []
    for p in pairs:
        s_acc, d_acc = g.account_ids[g.src[p]], g.account_ids[g.dst[p]]
        bridging = group.get(s_acc) is not None and group.get(d_acc) is not None and group[s_acc] != group[d_acc]
        edges.append({
            "id": edge_id(g.node_ids[g.src[p]], g.node_ids[g.dst[p]]),
            "source": g.node_ids[g.src[p]], "target": g.node_ids[g.dst[p]],
            "transaction_count": int(g.transaction_count[p]), "total_amount": int(g.total_amount[p]),
            "cross_bank": bool(g.cross_bank[p]),
            "first_timestamp": pd.Timestamp(g.first_ts[p]).to_pydatetime(),
            "last_timestamp": pd.Timestamp(g.last_ts[p]).to_pydatetime(),
            "connects_separate_groups": bridging,
        })
    edges.sort(key=lambda e: (not e["connects_separate_groups"], -e["total_amount"], e["id"]))
    truncated = len(edges) > max_edges
    edges = edges[:max_edges]
    nodes = [{
        "id": r.pseudonymous_id, "account_id": a, "bank_id": r.bank_id, "account_type": r.account_type,
        "shared_risk_score": r.sh_combined_score, "shared_risk_level": r.sh_risk_level,
        "single_bank_risk_score": None if pd.isna(r.sb_combined_score) else r.sb_combined_score,
        "single_bank_risk_level": r.sb_risk_level if isinstance(r.sb_risk_level, str) else None,
        "risk_delta": None if pd.isna(r.risk_delta) else r.risk_delta,
        "comparison_status": r.status, "shared_flagged": bool(r.sh_flagged),
        "single_bank_flagged": bool(r.sb_flagged), "single_bank_group": group.get(a),
        "suspicious_member": bool(r.sh_in_suspicious_cluster),
    } for a, r in members.iterrows()]
    banks = []
    for b, part in members.groupby("bank_id"):
        banks.append({
            "bank_id": b, "members": int(len(part)),
            "suspicious_members": int(part["sh_in_suspicious_cluster"].sum()),
            "shared_flagged": int(part["sh_flagged"].sum()),
            "single_bank_flagged": int(part["sb_flagged"].sum()),
            "single_bank_groups": sorted({group[a] for a in part.index if a in group}),
        })
    return {**item, "nodes": nodes, "edges": edges, "edges_truncated": truncated, "max_edges": max_edges,
            "bank_breakdown": banks}
