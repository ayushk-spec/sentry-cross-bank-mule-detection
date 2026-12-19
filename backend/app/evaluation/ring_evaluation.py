"""Evaluation of planted synthetic rings (ground truth ring IDs are used only here).

Member level, at a threshold, for each ring:
  FULLY_FLAGGED      every eligible member flagged
  PARTIALLY_FLAGGED  some, not all
  MISSED             none
  NO_ELIGIBLE_MEMBERS  no member has a prediction in this view
Coverage = flagged members / eligible members.

Structure level (independent of the threshold, because Phase 2 stores the high-scoring
members (score >= 50) of each suspicious cluster):
  identified_together  >= 2 members and >= half the ring sit in one detected suspicious cluster
  structurally matched  one-to-one match with a detected suspicious cluster at
                        Jaccard |ring ∩ cluster| / |ring ∪ cluster| >= 0.5
One-to-one matching (Hungarian algorithm) stops one detected cluster from counting as
several discovered rings. In the single-bank view each bank's clusters are separate
candidates: a ring split over banks can only be matched by one bank's fragment.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment

from app.evaluation.metrics import clean

MIN_JACCARD = 0.5
TOGETHER_SHARE = 0.5
STATUSES = ["FULLY_FLAGGED", "PARTIALLY_FLAGGED", "MISSED", "NO_ELIGIBLE_MEMBERS"]


def jaccard(a: frozenset, b: frozenset) -> float:
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def match_rings(ring_sets: dict[str, frozenset], cluster_sets: dict[str, frozenset],
                min_jaccard: float = MIN_JACCARD) -> dict[str, tuple[str, float]]:
    """One-to-one ring -> cluster matches with Jaccard >= min_jaccard."""
    r_ids = [r for r in sorted(ring_sets) if ring_sets[r]]
    c_ids = sorted(cluster_sets)
    if not r_ids or not c_ids:
        return {}
    j = np.array([[jaccard(ring_sets[r], cluster_sets[c]) for c in c_ids] for r in r_ids])
    gain = np.where(j >= min_jaccard, j, 0.0)
    rows, cols = linear_sum_assignment(-gain)
    return {r_ids[i]: (c_ids[k], float(j[i, k])) for i, k in zip(rows, cols) if j[i, k] >= min_jaccard}


def ring_status(eligible: int, flagged: int) -> str:
    if eligible == 0:
        return "NO_ELIGIBLE_MEMBERS"
    if flagged == eligible:
        return "FULLY_FLAGGED"
    return "PARTIALLY_FLAGGED" if flagged else "MISSED"


@dataclass
class RingView:
    per_ring: dict[str, dict]
    summary: dict
    ring_max: np.ndarray  # highest eligible member score per ring with eligible members
    ring_min: np.ndarray  # lowest


def evaluate_view(rings: pd.DataFrame, scores: pd.Series, clusters: dict[str, frozenset],
                  threshold: float) -> RingView:
    """rings: index ring_id, column members. scores: eligible accounts -> score in this view.
    clusters: detected suspicious clusters (key -> high-scoring member account IDs)."""
    ring_sets = {r: frozenset(m for m in members if m in scores.index)
                 for r, members in rings["members"].items()}
    matches = match_rings(ring_sets, clusters)
    out, highs, lows = {}, [], []
    for ring_id, members in ring_sets.items():
        s = scores.reindex(sorted(members)).to_numpy(dtype=float)
        n, n_flag = len(s), int((s >= threshold).sum())
        if n:
            highs.append(s.max())
            lows.append(s.min())
        best_key, best_overlap = None, 0
        for key, members_c in clusters.items():
            overlap = len(members & members_c)
            if overlap > best_overlap:
                best_key, best_overlap = key, overlap
        share = best_overlap / n if n else 0.0
        match = matches.get(ring_id)
        out[ring_id] = {
            "eligible_members": n,
            "flagged_members": n_flag,
            "missed_members": n - n_flag,
            "coverage": clean(n_flag / n) if n else None,
            "status": ring_status(n, n_flag),
            "max_member_score": clean(s.max(), 2) if n else None,
            "min_member_score": clean(s.min(), 2) if n else None,
            "largest_group_in_one_cluster": best_overlap,
            "largest_group_cluster": best_key,
            "largest_group_share": clean(share),
            "identified_together": best_overlap >= 2 and share >= TOGETHER_SHARE,
            "structurally_matched": match is not None,
            "matched_cluster": match[0] if match else None,
            "match_jaccard": clean(match[1]) if match else None,
        }
    members = frozenset().union(*ring_sets.values()) if ring_sets else frozenset()
    distinct = scores.reindex(sorted(members)).to_numpy(dtype=float)
    summary = summarise(out, len(clusters), len(set(m[0] for m in matches.values())))
    summary["distinct_ring_members"] = len(distinct)
    summary["distinct_ring_members_flagged"] = int((distinct >= threshold).sum())
    return RingView(out, summary, np.array(highs, dtype=float), np.array(lows, dtype=float))


def summarise(per_ring: dict[str, dict], clusters: int, matched_clusters: int) -> dict:
    """Ring counts. Member counts are per ring membership: an account in two rings counts twice."""
    items = list(per_ring.values())
    counts = {s: sum(1 for r in items if r["status"] == s) for s in STATUSES}
    eligible = sum(r["eligible_members"] for r in items)
    flagged = sum(r["flagged_members"] for r in items)
    return {
        "planted_rings": len(items),
        "fully_flagged": counts["FULLY_FLAGGED"],
        "partially_flagged": counts["PARTIALLY_FLAGGED"],
        "missed": counts["MISSED"],
        "no_eligible_members": counts["NO_ELIGIBLE_MEMBERS"],
        "rings_with_flagged_member": counts["FULLY_FLAGGED"] + counts["PARTIALLY_FLAGGED"],
        "ring_memberships": eligible,
        "ring_memberships_flagged": flagged,
        "member_coverage": clean(flagged / eligible) if eligible else None,
        "identified_together": sum(1 for r in items if r["identified_together"]),
        "structurally_matched": sum(1 for r in items if r["structurally_matched"]),
        "detected_suspicious_clusters": clusters,
        "suspicious_clusters_matching_a_ring": matched_clusters,
        "suspicious_clusters_not_matching_a_ring": clusters - matched_clusters,
    }
