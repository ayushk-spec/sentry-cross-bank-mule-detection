"""Classification and ranking metrics with explicit handling of undefined values.

All ratios are between 0 and 1. A metric whose denominator is 0 is undefined: it is
returned as None together with the reason, never silently replaced by 0 or 1.

F1 is computed as 2TP / (2TP + FP + FN). This equals 2PR / (P + R) whenever precision
and recall are both defined and not both 0, and it is also what scikit-learn computes.
It is undefined only when there are no actual positives and nothing is flagged.
"""

import math

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from app.evaluation.confusion_matrix import Confusion

METRICS = ["precision", "recall", "f1_score", "accuracy", "false_positive_rate", "false_negative_rate",
           "specificity", "balanced_accuracy"]

REASONS = {
    "precision": "no accounts flagged (TP + FP = 0)",
    "recall": "no actual mule accounts (TP + FN = 0)",
    "f1_score": "no actual mules and no flagged accounts (2TP + FP + FN = 0)",
    "accuracy": "no evaluated accounts",
    "false_positive_rate": "no legitimate accounts (FP + TN = 0)",
    "false_negative_rate": "no actual mule accounts (FN + TP = 0)",
    "specificity": "no legitimate accounts (TN + FP = 0)",
    "balanced_accuracy": "recall or specificity is undefined",
    "roc_auc": "needs both mule and legitimate accounts",
    "average_precision": "needs at least one actual mule account",
}


def ratio(num, den):
    """num / den with None where den == 0. Works on scalars and numpy arrays."""
    num = np.asarray(num, dtype=float)
    den = np.asarray(den, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(den > 0, num / np.where(den > 0, den, 1), np.nan)
    return out


def metric_arrays(tp, tn, fp, fn) -> dict[str, np.ndarray]:
    """Every metric as a float array (NaN = undefined)."""
    tp, tn, fp, fn = (np.asarray(x, dtype=float) for x in (tp, tn, fp, fn))
    recall = ratio(tp, tp + fn)
    specificity = ratio(tn, tn + fp)
    return {
        "precision": ratio(tp, tp + fp),
        "recall": recall,
        "f1_score": ratio(2 * tp, 2 * tp + fp + fn),
        "accuracy": ratio(tp + tn, tp + tn + fp + fn),
        "false_positive_rate": ratio(fp, fp + tn),
        "false_negative_rate": ratio(fn, fn + tp),
        "specificity": specificity,
        "balanced_accuracy": (recall + specificity) / 2,  # NaN if either is undefined
    }


def clean(x, digits: int = 6):
    """JSON-safe float: None for NaN/inf, rounded for output (full precision internally)."""
    if x is None:
        return None
    x = float(x)
    return round(x, digits) if math.isfinite(x) else None


def classification_metrics(c: Confusion) -> tuple[dict, dict]:
    """({metric: value or None}, {metric: reason} for undefined metrics)."""
    arrays = metric_arrays(c.tp, c.tn, c.fp, c.fn)
    values = {k: clean(v) for k, v in arrays.items()}
    undefined = {k: REASONS[k] for k, v in values.items() if v is None}
    return values, undefined


def ranking_metrics(y_true: np.ndarray, scores: np.ndarray) -> tuple[dict, dict]:
    """ROC-AUC and average precision from continuous scores (not binary predictions)."""
    y = np.asarray(y_true, dtype=bool)
    s = np.asarray(scores, dtype=float)
    n_pos, n = int(y.sum()), len(y)
    values = {"roc_auc": None, "average_precision": None,
              "positive_prevalence": clean(n_pos / n) if n else None}
    if n_pos and n_pos < n:
        values["roc_auc"] = clean(roc_auc_score(y, s))
    if n_pos:
        values["average_precision"] = clean(average_precision_score(y, s))
    undefined = {k: REASONS[k] for k in ("roc_auc", "average_precision") if values[k] is None}
    return values, undefined


def percentage_points(single, shared):
    """Difference of two ratios in percentage points (shared - single); None if either is None."""
    if single is None or shared is None:
        return None
    return round((shared - single) * 100, 4)
