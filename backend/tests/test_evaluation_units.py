"""Evaluation maths on hand-built examples with known answers, cross-checked against
scikit-learn. No database."""

import json

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from app.evaluation.comparison_evaluation import account_transitions, differences, ring_moves
from app.evaluation.confusion_matrix import Confusion, confusion, confusion_sweep
from app.evaluation.ground_truth import aggregate_labels, fingerprint, rings
from app.evaluation.metrics import classification_metrics, ranking_metrics
from app.evaluation.pattern_evaluation import pattern_performance
from app.evaluation.ring_evaluation import evaluate_view, jaccard, match_rings
from app.evaluation.threshold_analysis import candidates, pr_points, ring_sweep, roc_points, sweep, threshold_grid


def metrics_for(y, s, t):
    c = confusion(np.array(y, bool), np.array(s, float), t)
    values, undefined = classification_metrics(c)
    return c, values, undefined


# ---------------------------------------------------------------- confusion and metrics
def test_known_example_matches_formulas_and_sklearn():
    y = [1, 1, 1, 0, 0, 0, 0, 0, 0, 0]
    s = [90, 75, 40, 80, 20, 10, 5, 70, 0, 30]
    c, m, undefined = metrics_for(y, s, 70)
    assert (c.tp, c.fp, c.fn, c.tn) == (2, 2, 1, 5) and c.total == 10 and not undefined
    assert m["precision"] == pytest.approx(0.5) and m["recall"] == pytest.approx(2 / 3)
    assert m["f1_score"] == pytest.approx(2 * 0.5 * (2 / 3) / (0.5 + 2 / 3), abs=1e-6)
    assert m["accuracy"] == pytest.approx(0.7) and m["false_positive_rate"] == pytest.approx(2 / 7, abs=1e-6)
    assert m["false_negative_rate"] == pytest.approx(1 / 3, abs=1e-6) and m["specificity"] == pytest.approx(5 / 7, abs=1e-6)
    pred = np.array(s) >= 70
    assert m["precision"] == pytest.approx(precision_score(y, pred), abs=1e-6)
    assert m["recall"] == pytest.approx(recall_score(y, pred), abs=1e-6)
    assert m["f1_score"] == pytest.approx(f1_score(y, pred), abs=1e-6)
    assert m["accuracy"] == pytest.approx(accuracy_score(y, pred), abs=1e-6)
    assert m["balanced_accuracy"] == pytest.approx(balanced_accuracy_score(y, pred), abs=1e-6)
    assert confusion_matrix(y, pred).ravel().tolist() == [c.tn, c.fp, c.fn, c.tp]


def test_perfect_classification():
    c, m, undefined = metrics_for([1, 1, 0, 0], [99, 80, 10, 0], 50)
    assert (c.tp, c.tn, c.fp, c.fn) == (2, 2, 0, 0) and not undefined
    assert m == {"precision": 1.0, "recall": 1.0, "f1_score": 1.0, "accuracy": 1.0, "false_positive_rate": 0.0,
                 "false_negative_rate": 0.0, "specificity": 1.0, "balanced_accuracy": 1.0}


def test_all_positive_predictions_threshold_zero():
    c, m, _ = metrics_for([1, 0, 0, 0], [5, 0, 0, 1], 0)
    assert c.flagged == 4 and c.tp == 1 and c.fp == 3
    assert m["precision"] == 0.25 and m["recall"] == 1.0 and m["false_positive_rate"] == 1.0 and m["specificity"] == 0.0


def test_all_negative_predictions_threshold_100():
    c, m, undefined = metrics_for([1, 0, 0], [99.99, 50, 0], 100)
    assert c.flagged == 0 and c.fn == 1
    assert m["precision"] is None and "precision" in undefined  # 0/0: never silently 0 or 1
    assert m["recall"] == 0.0 and m["f1_score"] == 0.0 and m["false_positive_rate"] == 0.0
    assert f1_score([1, 0, 0], [0, 0, 0], zero_division=0) == m["f1_score"]


def test_no_actual_positive_accounts():
    c, m, undefined = metrics_for([0, 0, 0], [80, 10, 0], 70)
    assert c.fp == 1 and c.actual_positive == 0
    assert m["recall"] is None and m["false_negative_rate"] is None and m["balanced_accuracy"] is None
    assert m["precision"] == 0.0 and m["f1_score"] == 0.0
    assert set(undefined) == {"recall", "false_negative_rate", "balanced_accuracy"}
    r, ru = ranking_metrics(np.array([0, 0, 0], bool), np.array([80, 10, 0.0]))
    assert r["roc_auc"] is None and r["average_precision"] is None and set(ru) == {"roc_auc", "average_precision"}


def test_no_actual_negative_accounts():
    c, m, undefined = metrics_for([1, 1], [80, 10], 70)
    assert m["false_positive_rate"] is None and m["specificity"] is None and m["precision"] == 1.0
    assert m["recall"] == 0.5 and set(undefined) == {"false_positive_rate", "specificity", "balanced_accuracy"}
    r, _ = ranking_metrics(np.array([1, 1], bool), np.array([80, 10.0]))
    assert r["roc_auc"] is None and r["average_precision"] == 1.0


def test_empty_population_is_all_undefined():
    _, m, undefined = metrics_for([], [], 70)
    assert all(v is None for k, v in m.items() if k != "f1_score") and m["f1_score"] is None
    assert set(undefined) == set(m)


def test_severe_class_imbalance_against_sklearn():
    rng = np.random.default_rng(11)
    y = np.zeros(5000, bool)
    y[rng.choice(5000, 7, replace=False)] = True
    s = np.round(np.where(y, rng.uniform(40, 100, 5000), rng.uniform(0, 75, 5000)), 2)
    for t in (0, 33.3, 50, 70, 74.99, 100):
        c, m, _ = metrics_for(y, s, t)
        pred = s >= t
        assert m["precision"] == (None if pred.sum() == 0 else pytest.approx(precision_score(y, pred), abs=1e-6))
        assert m["recall"] == pytest.approx(recall_score(y, pred), abs=1e-6)
        assert m["f1_score"] == pytest.approx(f1_score(y, pred, zero_division=0), abs=1e-6)
        assert m["accuracy"] == pytest.approx(accuracy_score(y, pred), abs=1e-6)
    r, _ = ranking_metrics(y, s)
    assert r["roc_auc"] == pytest.approx(roc_auc_score(y, s), abs=1e-6)
    assert r["average_precision"] == pytest.approx(average_precision_score(y, s), abs=1e-6)
    assert r["positive_prevalence"] == pytest.approx(7 / 5000)


def test_threshold_equal_to_score_is_flagged():
    c, _, _ = metrics_for([1, 0], [70.0, 69.99], 70.0)
    assert (c.tp, c.fp, c.tn) == (1, 0, 1)
    c2, _, _ = metrics_for([1, 0], [55.55, 55.54], 55.55)  # decimal threshold
    assert c2.tp == 1 and c2.fp == 0


def test_identity_tp_tn_fp_fn_sums_to_population():
    rng = np.random.default_rng(2)
    y, s = rng.random(300) < 0.1, rng.uniform(0, 100, 300)
    for t in np.linspace(0, 100, 21):
        assert confusion(y, s, t).total == 300


# ---------------------------------------------------------------- sweep
def test_sweep_matches_pointwise_and_is_monotonic():
    rng = np.random.default_rng(5)
    y = rng.random(400) < 0.08
    s = np.round(rng.uniform(0, 100, 400), 2)
    s[:5] = [0, 100, 50, 50, 70]
    grid = threshold_grid(0.5)
    assert grid[0] == 0 and grid[-1] == 100 and len(grid) == 201
    rows = sweep(y, s, grid)
    for row in rows:
        c, m, _ = metrics_for(y, s, row["threshold"])
        assert (row["true_positives"], row["false_positives"], row["false_negatives"], row["true_negatives"]) == \
               (c.tp, c.fp, c.fn, c.tn)
        assert row["precision"] == m["precision"] and row["f1_score"] == m["f1_score"]
    flagged = [r["flagged_accounts"] for r in rows]
    assert all(a >= b for a, b in zip(flagged, flagged[1:]))  # higher threshold never flags more
    assert len(threshold_grid(1.0)) == 101 and json.dumps(rows)


def test_confusion_sweep_handles_ties_at_threshold():
    out = confusion_sweep(np.array([1, 0, 1], bool), np.array([70.0, 70.0, 69.99]), np.array([69.99, 70.0, 70.01]))
    assert out["tp"].tolist() == [2, 1, 0] and out["fp"].tolist() == [1, 1, 0]


def test_ring_sweep_counts():
    r = ring_sweep(np.array([90.0, 60.0, 20.0]), np.array([80.0, 10.0, 5.0]), np.array([0, 50, 85, 95]))
    assert r["rings_with_flagged_member"].tolist() == [3, 2, 1, 0]
    assert r["rings_fully_flagged"].tolist() == [3, 1, 0, 0]
    assert r["rings_missed"].tolist() == [0, 1, 2, 3]


# ---------------------------------------------------------------- candidates and curves
def test_threshold_candidates():
    y = np.array([1, 1, 1, 0, 0, 0, 0, 0], bool)
    s = np.array([90, 80, 30, 85, 40, 20, 10, 0.0])
    rows = sweep(y, s, threshold_grid(5))
    picks = {p["criterion"]: p for p in candidates(rows, min_precision=0.9, min_recall=0.9, fp_cost=1, fn_cost=10)}
    best = max(r["f1_score"] for r in rows if r["f1_score"] is not None)
    assert picks["highest_f1"]["selection_metrics"]["f1_score"] == best
    # ties go to the higher threshold
    assert picks["highest_f1"]["threshold"] == max(r["threshold"] for r in rows if r["f1_score"] == best)
    p = picks["max_recall_at_min_precision"]
    assert p["selection_metrics"]["precision"] >= 0.9 and p["threshold"] > 85
    assert picks["max_precision_at_min_recall"]["selection_metrics"]["recall"] >= 0.9
    cost = picks["lowest_cost"]
    assert cost["cost"] == min(r["false_positives"] + 10 * r["false_negatives"] for r in rows)
    none = {p["criterion"]: p for p in candidates(rows, min_precision=1.0, min_recall=1.0, fp_cost=1, fn_cost=1)}
    assert none["max_precision_at_min_recall"]["threshold"] is not None  # recall 1 at threshold <= 30
    impossible = candidates(sweep(np.array([1, 0], bool), np.array([10.0, 90.0]), threshold_grid(10)),
                            min_precision=1.0, min_recall=0.5, fp_cost=1, fn_cost=1)
    assert impossible[1]["threshold"] is None and "No threshold" in impossible[1]["explanation"]


def test_curves_are_json_safe_and_handle_single_class():
    y = np.array([1, 0, 1, 0, 0], bool)
    s = np.array([90, 80, 70, 10, 0.0])
    roc = roc_points(y, s)
    assert roc[0]["threshold"] is None  # scikit-learn's first threshold is +inf
    assert roc[-1]["false_positive_rate"] == 1.0 and roc[-1]["true_positive_rate"] == 1.0
    pr = pr_points(y, s)
    assert pr[-1] == {"threshold": None, "precision": 1.0, "recall": 0.0}
    json.dumps({"roc": roc, "pr": pr}, allow_nan=False)
    assert roc_points(np.array([0, 0], bool), np.array([1.0, 2.0])) == []
    assert pr_points(np.array([0, 0], bool), np.array([1.0, 2.0])) == []


# ---------------------------------------------------------------- labels
def label_rows(rows):
    return pd.DataFrame(rows, columns=["account_id", "is_mule", "pattern_type", "ring_id"])


def test_labels_multiple_patterns_duplicates_and_conflicts():
    rows = label_rows([
        ("a", True, "GAT", "GAT-01"), ("a", True, "CAL", "CAL-01"), ("a", True, "GAT", "GAT-01"),
        ("b", True, "CAL", "CAL-01"), ("c", False, None, None), ("c", False, None, None),
        ("d", True, "GAT", "GAT-02"), ("d", False, None, None),  # conflicting
        ("e", False, "RBF", None),  # legitimate row with a pattern: inconsistent
    ])
    labels = aggregate_labels(rows)
    assert list(labels.index) == ["a", "b", "c", "d", "e"]  # duplicates collapse to one account
    assert labels.at["a", "patterns"] == frozenset({"GAT", "CAL"}) and labels.at["a", "rings"] == frozenset({"GAT-01", "CAL-01"})
    assert labels["consistent"].tolist() == [True, True, True, False, False]
    r = rings(rows)
    assert r.at["CAL-01", "members"] == ("a", "b") and r.at["GAT-01", "members"] == ("a",)
    assert r.at["CAL-01", "pattern"] == "CAL"
    assert fingerprint(rows) == fingerprint(rows.iloc[::-1]) != fingerprint(rows.iloc[1:])


def test_pattern_performance_counts_multi_pattern_accounts_per_pattern():
    frame = pd.DataFrame({
        "patterns": [frozenset({"GAT", "CAL"}), frozenset({"GAT"}), frozenset({"CAL"})],
        "sb_score": [80.0, 10.0, 75.0], "sh_score": [90.0, 72.0, 60.0],
        "sb_reasons": [frozenset({"GAT"}), frozenset(), frozenset({"PASS_THROUGH"})],
        "sh_reasons": [frozenset({"CAL"}), frozenset({"GAT"}), frozenset()],
        "sb_primary_reason": ["GAT", None, "PASS_THROUGH"], "sh_primary_reason": ["CAL", "GAT", None],
    }, index=["a", "b", "c"])
    out = {p["pattern"]: p for p in pattern_performance(frame, 70, {"single_bank": "sb_", "shared": "sh_"})}
    assert out["GAT"]["participating_accounts"] == 2 and out["CAL"]["participating_accounts"] == 2
    assert out["GAT"]["accounts_also_in_other_patterns"] == 1
    assert out["GAT"]["single_bank"]["recall"] == 0.5 and out["GAT"]["shared"]["recall"] == 1.0
    assert out["GAT"]["recall_change_pp"] == 50.0
    # flagged in the shared view but named as CAL, not GAT: detected, pattern not identified
    assert out["GAT"]["shared"]["flagged_with_pattern_reason"] == 1 and out["GAT"]["shared"]["pattern_reason_rate"] == 0.5
    assert out["CAL"]["single_bank"]["flagged"] == 2 and out["CAL"]["single_bank"]["flagged_with_pattern_reason"] == 0
    assert out["DMR"]["available"] is False and out["DMR"]["shared"] is None


# ---------------------------------------------------------------- rings
def test_jaccard_and_one_to_one_matching():
    assert jaccard(frozenset("ab"), frozenset("bc")) == pytest.approx(1 / 3)
    ring_sets = {"R1": frozenset("abcd"), "R2": frozenset("abce")}
    clusters = {"C1": frozenset("abcd")}
    m = match_rings(ring_sets, clusters)
    assert list(m) == ["R1"] and m["R1"] == ("C1", 1.0)  # one cluster cannot verify two rings
    assert match_rings({"R": frozenset("ab")}, {"C": frozenset("abcde")}) == {}  # 0.4 < 0.5
    assert match_rings({"R": frozenset("ab")}, {"C": frozenset("abcd")}) == {"R": ("C", 0.5)}  # boundary
    assert match_rings({}, clusters) == {} and match_rings(ring_sets, {}) == {}


def test_ring_statuses_and_structure():
    ring_table = pd.DataFrame({"members": [("a1", "a2", "b1"), ("c1", "c2"), ("d1", "d2")]},
                              index=pd.Index(["R1", "R2", "R3"], name="ring_id"))
    scores = pd.Series({"a1": 90.0, "a2": 80.0, "b1": 75.0, "c1": 72.0, "c2": 10.0, "d1": 5.0, "d2": 1.0})
    clusters = {"CL-1": frozenset({"a1", "a2", "b1", "x"}), "CL-2": frozenset({"c1", "y", "z"})}
    rv = evaluate_view(ring_table, scores, clusters, 70)
    r1, r2, r3 = rv.per_ring["R1"], rv.per_ring["R2"], rv.per_ring["R3"]
    assert (r1["status"], r2["status"], r3["status"]) == ("FULLY_FLAGGED", "PARTIALLY_FLAGGED", "MISSED")
    assert r2["coverage"] == 0.5 and r2["flagged_members"] == 1 and r2["missed_members"] == 1
    assert r1["structurally_matched"] and r1["matched_cluster"] == "CL-1" and r1["match_jaccard"] == 0.75
    assert r1["identified_together"] and not r2["identified_together"]  # only 1 member of R2 in CL-2
    assert rv.summary["structurally_matched"] == 1 and rv.summary["suspicious_clusters_not_matching_a_ring"] == 1
    assert rv.summary["ring_memberships"] == 7 and rv.summary["ring_memberships_flagged"] == 4
    assert sorted(rv.ring_max.tolist()) == [5.0, 72.0, 90.0] and sorted(rv.ring_min.tolist()) == [1.0, 10.0, 75.0]


def test_single_bank_fragments_are_not_merged():
    """A ring split over two banks: each bank's local cluster holds only its own fragment."""
    ring_table = pd.DataFrame({"members": [("a1", "a2", "b1", "b2")]}, index=pd.Index(["R"], name="ring_id"))
    scores = pd.Series({"a1": 80.0, "a2": 80.0, "b1": 80.0, "b2": 80.0})
    local = {"BANK_A/CL-1": frozenset({"a1", "a2"}), "BANK_B/CL-1": frozenset({"b1", "b2"})}
    rv = evaluate_view(ring_table, scores, local, 70)
    r = rv.per_ring["R"]
    assert r["status"] == "FULLY_FLAGGED" and r["identified_together"]  # half the ring in one cluster
    assert r["structurally_matched"] and r["match_jaccard"] == 0.5  # each fragment alone: 2/4
    shared = evaluate_view(ring_table, scores, {"CL-9": frozenset({"a1", "a2", "b1", "b2"})}, 70)
    assert shared.per_ring["R"]["match_jaccard"] == 1.0
    three = pd.DataFrame({"members": [("a1", "b1", "c1")]}, index=pd.Index(["R"], name="ring_id"))
    split = evaluate_view(three, pd.Series({"a1": 80.0, "b1": 80.0, "c1": 80.0}),
                          {"BANK_A/CL-1": frozenset({"a1"}), "BANK_B/CL-1": frozenset({"b1"})}, 70)
    assert not split.per_ring["R"]["structurally_matched"] and not split.per_ring["R"]["identified_together"]


def test_ring_with_no_eligible_members():
    ring_table = pd.DataFrame({"members": [("z1", "z2")]}, index=pd.Index(["R"], name="ring_id"))
    rv = evaluate_view(ring_table, pd.Series({"a": 1.0}), {}, 70)
    assert rv.per_ring["R"]["status"] == "NO_ELIGIBLE_MEMBERS" and rv.per_ring["R"]["coverage"] is None
    assert rv.summary["member_coverage"] is None and len(rv.ring_max) == 0


# ---------------------------------------------------------------- comparison
def test_differences_report_decreases_honestly():
    y = np.array([1, 1, 1, 0, 0], bool)
    single_flag = np.array([1, 1, 0, 0, 0], bool)
    shared_flag = np.array([1, 0, 0, 1, 1], bool)  # worse: loses a mule, adds false positives
    t = account_transitions(y, single_flag, shared_flag)
    assert t["additional_mules_detected"] == 0 and t["previously_detected_mules_missed"] == 1
    assert t["new_false_positives"] == 2

    def block(flags):
        c = Confusion(tp=int((y & flags).sum()), tn=int((~y & ~flags).sum()), fp=int((~y & flags).sum()),
                      fn=int((y & ~flags).sum()))
        return {"confusion_matrix": c.as_dict(), "metrics": classification_metrics(c)[0]}

    d = differences(block(single_flag), block(shared_flag), t, None, None, None)
    assert d["net_true_positive_change"] == -1 and d["false_positive_change"] == 2
    assert d["precision_change_pp"] == pytest.approx(-100 + 100 / 3, abs=1e-3)
    assert d["recall_change_pp"] == pytest.approx(-100 / 3, abs=1e-3)


def test_identical_views_give_zero_differences():
    y = np.array([1, 0, 1, 0], bool)
    f = np.array([1, 0, 0, 1], bool)
    c = Confusion(tp=1, tn=1, fp=1, fn=1)
    blk = {"confusion_matrix": c.as_dict(), "metrics": classification_metrics(c)[0]}
    d = differences(blk, blk, account_transitions(y, f, f), None, None, None)
    changes = {k: v for k, v in d.items() if "change" in k or k.startswith(("additional_", "previously_", "new_"))
               or k == "false_positives_removed"}
    assert len(changes) >= 12 and all(v == 0 for v in changes.values())
    assert d["mules_detected_in_both"] == 1 and d["false_positives_in_both"] == 1
    per = {"R": {"status": "MISSED", "structurally_matched": False}}
    assert set(ring_moves(per, per).values()) == {0}
