"""Confusion matrix from continuous scores, for one threshold or many at once.

Prediction rule: flagged (predicted positive) when combined score >= threshold.
For many thresholds the counts come from sorted scores and binary search, so a full
0-100 sweep is one vectorised pass, not 101 separate evaluations.
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Confusion:
    tp: int
    tn: int
    fp: int
    fn: int

    @property
    def total(self) -> int:
        return self.tp + self.tn + self.fp + self.fn

    @property
    def actual_positive(self) -> int:
        return self.tp + self.fn

    @property
    def actual_negative(self) -> int:
        return self.tn + self.fp

    @property
    def flagged(self) -> int:
        return self.tp + self.fp

    def as_dict(self) -> dict:
        return {"true_positives": self.tp, "true_negatives": self.tn,
                "false_positives": self.fp, "false_negatives": self.fn}


def confusion(y_true: np.ndarray, scores: np.ndarray, threshold: float) -> Confusion:
    y = np.asarray(y_true, dtype=bool)
    flagged = np.asarray(scores, dtype=float) >= threshold
    return Confusion(tp=int(np.sum(y & flagged)), tn=int(np.sum(~y & ~flagged)),
                     fp=int(np.sum(~y & flagged)), fn=int(np.sum(y & ~flagged)))


def confusion_sweep(y_true: np.ndarray, scores: np.ndarray, thresholds: np.ndarray) -> dict[str, np.ndarray]:
    """TP, FP, FN, TN arrays, one entry per threshold."""
    y = np.asarray(y_true, dtype=bool)
    s = np.asarray(scores, dtype=float)
    t = np.asarray(thresholds, dtype=float)
    pos = np.sort(s[y])
    neg = np.sort(s[~y])
    # Elements >= t = n - (elements < t); searchsorted 'left' counts elements < t.
    tp = len(pos) - np.searchsorted(pos, t, side="left")
    fp = len(neg) - np.searchsorted(neg, t, side="left")
    return {"tp": tp, "fp": fp, "fn": len(pos) - tp, "tn": len(neg) - fp}
