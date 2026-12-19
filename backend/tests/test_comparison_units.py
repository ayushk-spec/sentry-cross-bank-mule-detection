"""Unit tests for the cross-bank comparison logic on small hand-built inputs (no database)."""

import numpy as np
import pandas as pd
import pytest

from app.services.cluster_comparison import fragment_targets, match_memberships, merged_groups
from app.services.comparison_context import classify_scores
from app.services.comparison_explanations import explain, feature_changes
from app.services.network_comparison import (
    SimulationGraph,
    compare_neighbourhoods,
    edge_id,
    edge_status,
    node_status,
)

T0 = pd.Timestamp("2026-01-10")


# ---------------------------------------------------------------- account classification
def test_classification_and_threshold_boundary():
    idx = list("abcdefg")
    single = pd.Series([69.99, 70.0, 80.0, 75.0, 10.0, np.nan, 50.0], index=idx)
    shared = pd.Series([70.0, 70.0, 60.0, 90.0, 20.0, 80.0, np.nan], index=idx)
    comparable = single.notna() & shared.notna()
    s = classify_scores(single, shared, comparable, 70.0)
    assert s.to_dict() == {
        "a": "NEWLY_FLAGGED",  # exactly at the threshold counts as flagged
        "b": "FLAGGED_IN_BOTH",
        "c": "NO_LONGER_FLAGGED",
        "d": "FLAGGED_IN_BOTH",
        "e": "UNFLAGGED_IN_BOTH",
        "f": "INSUFFICIENT_DATA",  # missing single-bank score is never treated as 0
        "g": "INSUFFICIENT_DATA",
    }
    higher = classify_scores(single, shared, comparable, 85.0)
    assert higher["d"] == "NEWLY_FLAGGED" and higher["a"] == "UNFLAGGED_IN_BOTH"


def test_incomplete_evidence_is_insufficient_even_with_scores():
    single = pd.Series([90.0], index=["x"])
    shared = pd.Series([95.0], index=["x"])
    assert classify_scores(single, shared, pd.Series([False], index=["x"]), 70)["x"] == "INSUFFICIENT_DATA"


def test_identical_results_mean_zero_delta_and_no_change():
    single = pd.Series([12.5, 88.0, 70.0], index=list("abc"))
    s = classify_scores(single, single.copy(), single.notna(), 70.0)
    assert set(s) <= {"FLAGGED_IN_BOTH", "UNFLAGGED_IN_BOTH"}
    assert ((single.copy() - single) == 0).all()
    scores = {"behaviour_score": 40.0, "graph_score": 30.0, "anomaly_score": 20.0, "combined_score": 35.0}
    comps = {"ind_gat": 0.5, "context": 0.1, "contrib_gat": 10.0}
    feats = {"in_count": 4, "pagerank": 0.01, "cluster_id": "CL-001"}
    e = explain(status="UNFLAGGED_IN_BOTH", single=scores, shared=dict(scores), single_components=comps,
                shared_components=dict(comps), single_features=feats, shared_features=dict(feats),
                reach={"single_bank_reach_2hop": 9, "shared_reach_2hop": 9, "single_bank_counterparties": 3,
                       "shared_counterparties": 3},
                single_reasons={"GAT"}, shared_reasons={"GAT"}, single_cluster=None, shared_cluster=None)
    assert [c["code"] for c in e["codes"]] == ["NO_MATERIAL_CHANGE"]
    assert e["metrics"]["risk_delta"] == 0 and e["feature_changes"] == [] and e["component_changes"] == []
    assert e["metrics"]["new_reason_codes"] == [] and e["metrics"]["removed_reason_codes"] == []


def test_explanations_only_state_supported_changes():
    base = {"behaviour_score": 40.0, "graph_score": 30.0, "anomaly_score": 20.0, "combined_score": 35.0}
    shared = {"behaviour_score": 40.0, "graph_score": 90.0, "anomaly_score": 20.0, "combined_score": 65.0}
    e = explain(status="UNFLAGGED_IN_BOTH", single=base, shared=shared,
                single_components={"ind_cal": 0.0, "context": 0.1}, shared_components={"ind_cal": 0.8, "context": 0.6},
                single_features={"unique_neighbours": 3}, shared_features={"unique_neighbours": 3},
                reach={"single_bank_reach_2hop": 10, "shared_reach_2hop": 25, "single_bank_counterparties": 3,
                       "shared_counterparties": 3},
                single_reasons=set(), shared_reasons={"CAL"}, single_cluster=None, shared_cluster=None)
    codes = {c["code"] for c in e["codes"]}
    assert {"ADDITIONAL_CONNECTIONS_VISIBLE", "NEW_PATTERN_EVIDENCE", "NETWORK_CONTEXT_CHANGED",
            "GRAPH_RISK_INCREASED"} <= codes
    assert "RISK_REDUCED_WITH_CONTEXT" not in codes and "ANOMALY_BASELINE_CHANGED" not in codes
    assert e["metrics"]["additional_connections_2hop"] == 15 and e["metrics"]["new_reason_codes"] == ["CAL"]

    lower = explain(status="NO_LONGER_FLAGGED", single=shared, shared=base,
                    single_components={"contrib_gat": 30.0}, shared_components={"contrib_gat": 5.0},
                    single_features={}, shared_features={}, reach={}, single_reasons={"GAT"}, shared_reasons=set(),
                    single_cluster=None, shared_cluster=None)
    assert "RISK_REDUCED_WITH_CONTEXT" in {c["code"] for c in lower["codes"]}
    assert lower["metrics"]["removed_reason_codes"] == ["GAT"]

    missing = explain(status="INSUFFICIENT_DATA", single={}, shared=shared, single_components={},
                      shared_components={}, single_features={}, shared_features={}, reach={},
                      single_reasons=set(), shared_reasons=set(), single_cluster=None, shared_cluster=None)
    assert missing["codes"] == []


def test_feature_changes_ignore_run_local_ids_and_noise():
    out = feature_changes({"cluster_id": "CL-001", "a": 1.0, "b": 2.0}, {"cluster_id": "CL-009", "a": 1.0000001, "b": 3.0})
    assert [f["feature"] for f in out] == ["b"]


# ---------------------------------------------------------------- network comparison
def small_graph(pairs, accounts):
    acc = pd.DataFrame([{"account_id": a, "pseudonymous_id": f"PSN-{a}", "bank_id": b, "account_type": "individual"}
                        for a, b in accounts.items()])
    rows = [{"sender": s, "receiver": r, "total_amount": amt, "transaction_count": 1, "first_timestamp": T0,
             "last_timestamp": T0, "cross_bank": accounts[s] != accounts[r]} for s, r, amt in pairs]
    return SimulationGraph.from_frames("SIM", acc, pd.DataFrame(rows))


ACCOUNTS = {"a1": "A", "a2": "A", "b1": "B", "b2": "B", "c1": "C"}
PAIRS = [("a1", "b1", 500), ("b1", "a1", 50), ("b1", "b2", 1000), ("b2", "c1", 400), ("c1", "a2", 10), ("a1", "a2", 300)]


def pair_index(g, s, r):
    return next(p for p in range(len(g.src)) if g.account_ids[g.src[p]] == s and g.account_ids[g.dst[p]] == r)


def test_common_and_new_nodes_and_edges():
    g = small_graph(PAIRS, ACCOUNTS)
    a1 = g.index_of_account["a1"]
    nc = compare_neighbourhoods(g, a1, depth=2, max_nodes=50, max_edges=50)
    name = lambda ns: {g.account_ids[n] for n in ns}  # noqa: E731
    assert name(nc.shared_hops) == {"a1", "a2", "b1", "b2", "c1"}
    assert name(nc.single_hops) == {"a1", "a2", "b1", "c1"}  # b1->b2 is invisible to bank A
    assert name(nc.left_hops) == name(nc.single_hops)
    assert {g.account_ids[n] for n in nc.right_nodes if node_status(nc, n) == "new"} == {"b2"}
    visible = g.visible_mask("A")
    left = set(nc.left_pairs)
    status = {(g.account_ids[g.src[p]], g.account_ids[g.dst[p]]): edge_status(nc, p, visible, left) for p in nc.right_pairs}
    assert status == {("a1", "b1"): "common", ("b1", "a1"): "common", ("c1", "a2"): "common",
                      ("a1", "a2"): "common", ("b1", "b2"): "shared_only", ("b2", "c1"): "shared_only"}


def test_directed_edge_ids_are_distinct_and_stable():
    g = small_graph(PAIRS, ACCOUNTS)
    p1, p2 = pair_index(g, "a1", "b1"), pair_index(g, "b1", "a1")
    e1 = edge_id(g.node_ids[g.src[p1]], g.node_ids[g.dst[p1]])
    e2 = edge_id(g.node_ids[g.src[p2]], g.node_ids[g.dst[p2]])
    assert e1 == "E-PSN-a1-PSN-b1" and e2 == "E-PSN-b1-PSN-a1" and e1 != e2


def test_depth_limit():
    g = small_graph(PAIRS, ACCOUNTS)
    nc = compare_neighbourhoods(g, g.index_of_account["a1"], depth=1, max_nodes=50, max_edges=50)
    assert {g.account_ids[n] for n in nc.shared_hops} == {"a1", "a2", "b1"}
    assert max(nc.shared_hops.values()) == 1 and max(nc.left_hops.values()) == 1
    assert all(node_status(nc, n) == "common" for n in nc.right_nodes)


def test_truncation_never_creates_false_new_items():
    # c2 is 2 hops away in the shared view (via b1, invisible to A) but 3 hops away in
    # bank A's view (a1-a5-a4-c2). With 4 nodes allowed, a4 is cut, so c2 cannot be
    # drawn in A's graph: it must be limit_affected, not new.
    accounts = {"a1": "A", "a4": "A", "a5": "A", "b1": "B", "c2": "C"}
    pairs = [("a1", "b1", 100), ("b1", "c2", 900), ("a1", "a5", 100), ("a5", "a4", 5), ("a4", "c2", 5)]
    g = small_graph(pairs, accounts)
    nc = compare_neighbourhoods(g, g.index_of_account["a1"], depth=3, max_nodes=4, max_edges=50)
    st = {g.account_ids[n]: node_status(nc, n) for n in nc.right_nodes}
    assert nc.nodes_truncated and len(nc.right_nodes) == 4
    assert st == {"a1": "common", "b1": "common", "a5": "common", "c2": "limit_affected"}
    visible = g.visible_mask("A")
    left = set(nc.left_pairs)
    for p in nc.right_pairs:
        if p in nc.single_pairs:
            assert edge_status(nc, p, visible, left) in ("common", "limit_affected")


def test_graphs_are_consistent_subsets_without_dangling_edges():
    rng = np.random.default_rng(3)
    accounts = {f"n{i:02d}": "ABC"[i % 3] for i in range(40)}
    names = list(accounts)
    pairs = {(names[a], names[b]) for a, b in rng.integers(0, 40, size=(120, 2)) if a != b}
    g = small_graph([(s, r, int(rng.integers(1, 1000))) for s, r in sorted(pairs)], accounts)
    for depth in (1, 2, 3):
        for max_nodes, max_edges in ((5, 5), (12, 20), (100, 500)):
            nc = compare_neighbourhoods(g, g.index_of_account["n00"], depth, max_nodes, max_edges)
            right = set(nc.right_nodes)
            assert set(nc.left_hops) <= right and len(right) <= max_nodes
            assert set(nc.left_pairs) <= set(nc.right_pairs) and len(nc.right_pairs) <= max_edges
            assert all(int(g.src[p]) in right and int(g.dst[p]) in right for p in nc.right_pairs)
            assert all(int(g.src[p]) in nc.left_hops and int(g.dst[p]) in nc.left_hops for p in nc.left_pairs)
            visible = g.visible_mask("A")
            assert all(visible[p] for p in nc.left_pairs)  # no shared-only data in the bank's graph
            assert set(nc.single_hops) <= set(nc.shared_hops) and nc.single_pairs <= nc.shared_pairs
            for n in nc.shared_hops:
                if nc.shared_hops[n] == 1:
                    assert n in nc.single_hops  # direct counterparties are always visible to the own bank


def test_reach_table_counts():
    g = small_graph(PAIRS, ACCOUNTS)
    r = g.reach_table()
    assert r.loc["a1", "shared_counterparties"] == 2 and r.loc["a1", "single_bank_counterparties"] == 2
    assert r.loc["a1", "shared_reach_2hop"] == 4  # a2, b1 + b2 (via b1), c1 (via a2)
    assert r.loc["a1", "single_bank_reach_2hop"] == 3  # b1->b2 is invisible to bank A
    assert r.loc["a1", "additional_reach_2hop"] == 1


# ---------------------------------------------------------------- cluster comparison
def test_clusters_matched_by_membership_not_ids():
    bank_of = {"a1": "A", "a2": "A", "b1": "B", "b2": "B"}
    shared = {"a1": "CL-009", "a2": "CL-009", "b1": "CL-009", "b2": "CL-002"}
    single = {"a1": ("A", "CL-001"), "a2": ("A", "CL-001"), "b1": ("B", "CL-001"), "b2": ("B", "CL-001")}
    m = {(x.shared_cluster_id, x.group): x for x in match_memberships(shared, single, bank_of)}
    assert set(m) == {("CL-009", "A/CL-001"), ("CL-009", "B/CL-001"), ("CL-002", "B/CL-001")}
    assert m[("CL-009", "A/CL-001")].jaccard == 1.0 and m[("CL-009", "A/CL-001")].overlap == 2
    assert m[("CL-009", "B/CL-001")].jaccard == 0.5  # {b1} vs {b1, b2}
    assert merged_groups(list(m.values()), "CL-009") == ["A/CL-001", "B/CL-001"]


def test_merged_within_one_bank():
    bank_of = {a: "A" for a in ("a1", "a2", "a3", "a4")}
    shared = {a: "CL-005" for a in bank_of}
    single = {"a1": ("A", "CL-001"), "a2": ("A", "CL-001"), "a3": ("A", "CL-002"), "a4": ("A", "CL-002")}
    ms = match_memberships(shared, single, bank_of)
    assert sorted(merged_groups(ms, "CL-005")) == ["A/CL-001", "A/CL-002"]
    assert all(x.jaccard == 0.5 for x in ms)


def test_fragmented_community():
    bank_of = {f"a{i}": "A" for i in range(1, 7)}
    single = {a: ("A", "CL-003") for a in bank_of}
    shared = {"a1": "X", "a2": "X", "a3": "X", "a4": "Y", "a5": "Y", "a6": "Y"}
    ms = match_memberships(shared, single, bank_of)
    assert sorted(fragment_targets(ms, "A/CL-003")) == ["X", "Y"]
    assert merged_groups(ms, "X") == ["A/CL-003"]  # one group only: not merged


def test_weak_overlap_is_not_significant():
    bank_of = {f"a{i}": "A" for i in range(10)}
    single = {a: ("A", "CL-001") for a in bank_of}
    shared = {**{f"a{i}": "BIG" for i in range(9)}, "a9": "SMALL"}
    ms = {x.shared_cluster_id: x for x in match_memberships(shared, single, bank_of)}
    assert ms["SMALL"].jaccard == 0.1 and not ms["SMALL"].significant
    assert ms["BIG"].significant and fragment_targets(list(ms.values()), "A/CL-001") == ["BIG"]
