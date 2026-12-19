"""Combined risk scoring and suspicious-cluster assessment (explicit stages).

Stage A  behaviour engine  -> behaviour_score (0-100)
Stage B  graph engine      -> graph_score (0-100)
Stage C  combined_score = behaviour_weight * behaviour + graph_weight * graph
         (0.5 / 0.5 by default). If an engine produced no result for an account, the
         combined score uses the available engine only, scaled by its own weight (missing
         evidence counts as zero, never as suspicious) and evidence_complete = false.
Stage D  clusters: Louvain communities are assessed using the finished combined scores.
         Cluster results never change account scores, so the two cannot inflate each other.

The flag threshold is applied when results are read, not here, so changing it never
requires re-running the engines.
"""

import numpy as np
import pandas as pd

from app.engines.detection_config import DEFAULT_CONFIG, DetectionConfig


def combine(
    behaviour: pd.DataFrame | None, graph: pd.DataFrame | None, cfg: DetectionConfig = DEFAULT_CONFIG
) -> pd.DataFrame:
    frames = [f for f in (behaviour, graph) if f is not None]
    if not frames:
        raise ValueError("at least one engine result is required")
    index = frames[0].index
    for f in frames[1:]:
        index = index.union(f.index)
    b = behaviour["behaviour_score"].reindex(index) if behaviour is not None else pd.Series(np.nan, index=index)
    g = graph["graph_score"].reindex(index) if graph is not None else pd.Series(np.nan, index=index)
    combined = cfg.behaviour_weight * b.fillna(0) + cfg.graph_weight * g.fillna(0)
    out = pd.DataFrame(index=index)
    out["behaviour_score"] = b.round(2)
    out["graph_score"] = g.round(2)
    out["combined_score"] = combined.clip(0, 100).round(2)
    out["evidence_complete"] = b.notna() & g.notna()
    out["risk_level"] = out["combined_score"].map(cfg.risk_level)
    return out


def is_flagged(score: float, threshold: float) -> bool:
    return score >= threshold


def assess_clusters(
    combined: pd.DataFrame,
    communities: dict[str, str],
    community_sizes: dict[str, int],
    transactions: pd.DataFrame,
    node_banks: dict[str, str],
    cfg: DetectionConfig = DEFAULT_CONFIG,
) -> list[dict]:
    """A community is marked suspicious only when at least
    `suspicious_cluster_min_members` of its scored accounts reach
    `suspicious_member_score` AND money moves directly between those accounts."""
    if transactions.empty:
        return []
    comm = pd.Series(communities)
    tx = transactions.assign(
        s_comm=transactions["sender"].map(comm), r_comm=transactions["receiver"].map(comm)
    )
    internal = tx[tx["s_comm"] == tx["r_comm"]]
    stats = internal.groupby("s_comm").agg(tx_count=("amount", "size"), volume=("amount", "sum"))
    scored = combined.assign(cluster_id=combined.index.map(comm))
    clusters = []
    for cid, size in community_sizes.items():
        if size < 2:
            continue
        members = scored[scored["cluster_id"] == cid]
        suspicious = members[members["combined_score"] >= cfg.suspicious_member_score]
        susp_ids = set(suspicious.index)
        links = internal[(internal["s_comm"] == cid) & internal["sender"].isin(susp_ids) & internal["receiver"].isin(susp_ids)]
        is_suspicious = len(susp_ids) >= cfg.suspicious_cluster_min_members and len(links) > 0
        if not is_suspicious and len(susp_ids) == 0:
            continue  # nothing noteworthy: not stored
        top = suspicious["combined_score"].sort_values(ascending=False).head(3)
        cluster_risk = float(top.mean() * min(1.0, len(susp_ids) / 3)) if len(top) else 0.0
        member_nodes = [n for n, c in communities.items() if c == cid]
        banks = sorted({node_banks.get(n) for n in member_nodes if node_banks.get(n)})
        clusters.append(
            {
                "cluster_id": cid,
                "community_size": int(size),
                "scored_members": int(len(members)),
                "suspicious_members": sorted(susp_ids),
                "bank_ids": banks,
                "transaction_count": int(stats["tx_count"].get(cid, 0)),
                "transaction_volume": int(stats["volume"].get(cid, 0)),
                "cluster_risk": round(cluster_risk, 2) if is_suspicious else 0.0,
                "is_suspicious": bool(is_suspicious),
                "evidence": {
                    "suspicious_member_count": len(susp_ids),
                    "links_between_suspicious_members": int(len(links)),
                    "value_between_suspicious_members": int(links["amount"].sum()),
                    "top_member_scores": [round(float(v), 2) for v in top],
                    "banks_among_suspicious_members": sorted({node_banks.get(n) for n in susp_ids if node_banks.get(n)}),
                    "rule": f">= {cfg.suspicious_cluster_min_members} members scoring >= "
                            f"{cfg.suspicious_member_score:g} with direct transfers between them",
                },
            }
        )
    return clusters
