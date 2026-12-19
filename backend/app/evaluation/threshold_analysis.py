"""Threshold sweep, candidate thresholds and ROC / precision-recall curves.

Everything works on stored scores: no detection engine, no model training, no database
write. A threshold candidate is a suggestion only; it is never applied automatically.
"""

import numpy as np
from sklearn.metrics import precision_recall_curve, roc_curve

from app.evaluation.confusion_matrix import confusion_sweep
from app.evaluation.metrics import METRICS, REASONS, clean, metric_arrays

SWEEP_METRICS = ["precision", "recall", "f1_score", "accuracy", "false_positive_rate", "false_negative_rate"]


def threshold_grid(step: float = 1.0, low: float = 0.0, high: float = 100.0) -> np.ndarray:
    n = int(round((high - low) / step))
    grid = np.round(low + step * np.arange(n + 1), 6)
    return grid[grid <= high + 1e-9]


def ring_sweep(ring_max: np.ndarray, ring_min: np.ndarray, thresholds: np.ndarray) -> dict[str, np.ndarray]:
    """Per threshold: rings with at least one member flagged, and fully flagged rings.
    ring_max / ring_min hold each ring's highest / lowest eligible member score."""
    mx = np.sort(np.asarray(ring_max, dtype=float))
    mn = np.sort(np.asarray(ring_min, dtype=float))
    any_flagged = len(mx) - np.searchsorted(mx, thresholds, side="left")
    fully = len(mn) - np.searchsorted(mn, thresholds, side="left")
    return {"rings_with_flagged_member": any_flagged, "rings_fully_flagged": fully,
            "rings_missed": len(mx) - any_flagged, "rings_partially_flagged": any_flagged - fully}


def sweep(y_true: np.ndarray, scores: np.ndarray, thresholds: np.ndarray,
          ring_max: np.ndarray | None = None, ring_min: np.ndarray | None = None) -> list[dict]:
    counts = confusion_sweep(y_true, scores, thresholds)
    m = metric_arrays(counts["tp"], counts["tn"], counts["fp"], counts["fn"])
    rings = ring_sweep(ring_max, ring_min, thresholds) if ring_max is not None else None
    rows = []
    for i, t in enumerate(thresholds):
        row = {"threshold": float(t), "flagged_accounts": int(counts["tp"][i] + counts["fp"][i]),
               "true_positives": int(counts["tp"][i]), "false_positives": int(counts["fp"][i]),
               "false_negatives": int(counts["fn"][i]), "true_negatives": int(counts["tn"][i])}
        row.update({k: clean(m[k][i]) for k in SWEEP_METRICS})
        if rings is not None:
            row.update({k: int(v[i]) for k, v in rings.items()})
        rows.append(row)
    return rows


def _pick(rows: list[dict], ok, key) -> dict | None:
    candidates = [r for r in rows if ok(r)]
    return max(candidates, key=key) if candidates else None


def candidates(rows: list[dict], *, min_precision: float, min_recall: float, fp_cost: float,
               fn_cost: float) -> list[dict]:
    """Candidate thresholds by four criteria. Ties go to the higher threshold (fewer alerts).

    rows: sweep rows (from sweep()) of the data used for SELECTION."""
    def defined(r, *keys):
        return all(r[k] is not None for k in keys)

    picks = [
        ("highest_f1", "Highest F1 score",
         _pick(rows, lambda r: defined(r, "f1_score"), lambda r: (r["f1_score"], r["threshold"])),
         "Balances precision and recall equally."),
        ("max_recall_at_min_precision", f"Highest recall with precision >= {min_precision:g}",
         _pick(rows, lambda r: defined(r, "precision", "recall") and r["precision"] >= min_precision,
               lambda r: (r["recall"], r["precision"], r["threshold"])),
         f"Catches the most mules while at least {min_precision:.0%} of flagged accounts are mules."),
        ("max_precision_at_min_recall", f"Highest precision with recall >= {min_recall:g}",
         _pick(rows, lambda r: defined(r, "precision", "recall") and r["recall"] >= min_recall,
               lambda r: (r["precision"], r["recall"], r["threshold"])),
         f"Fewest wrong alerts while still catching at least {min_recall:.0%} of mules."),
        ("lowest_cost", f"Lowest cost ({fp_cost:g} per false positive, {fn_cost:g} per false negative)",
         _pick(rows, lambda r: True,
               lambda r: (-(fp_cost * r["false_positives"] + fn_cost * r["false_negatives"]), r["threshold"])),
         "Minimises the weighted count of wrong alerts and missed mules; the costs are inputs, not facts."),
    ]
    out = []
    for criterion, title, row, why in picks:
        out.append({"criterion": criterion, "title": title, "threshold": row["threshold"] if row else None,
                    "selection_metrics": row,
                    "explanation": why if row else "No threshold on the grid meets this criterion.",
                    "cost": (fp_cost * row["false_positives"] + fn_cost * row["false_negatives"]) if row else None})
    return out


def roc_points(y_true: np.ndarray, scores: np.ndarray) -> list[dict]:
    y = np.asarray(y_true, dtype=bool)
    if y.all() or not y.any():
        return []
    fpr, tpr, thr = roc_curve(y, np.asarray(scores, dtype=float))
    return [{"threshold": clean(t), "false_positive_rate": clean(f), "true_positive_rate": clean(r)}
            for f, r, t in zip(fpr, tpr, thr)]


def pr_points(y_true: np.ndarray, scores: np.ndarray) -> list[dict]:
    y = np.asarray(y_true, dtype=bool)
    if not y.any():
        return []
    precision, recall, thr = precision_recall_curve(y, np.asarray(scores, dtype=float))
    # The last point (precision 1, recall 0) has no threshold.
    thr = list(thr) + [None]
    return [{"threshold": clean(t), "precision": clean(p), "recall": clean(r)}
            for p, r, t in zip(precision, recall, thr)]


__all__ = ["METRICS", "REASONS", "SWEEP_METRICS", "candidates", "pr_points", "roc_points", "sweep",
           "threshold_grid", "ring_sweep"]
