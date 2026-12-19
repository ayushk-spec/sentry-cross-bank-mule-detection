"""Single-bank baseline versus shared view on the SAME evaluated accounts.

Both views use one population (accounts with a compatible prediction in both views and a
ground-truth label), one threshold and one set of labels. Differences are shared minus
single-bank: a negative number means the shared view did worse, and is reported as such.
Ratio differences are in percentage points.
"""

import numpy as np

from app.evaluation.metrics import percentage_points

RATIO_METRICS = ["precision", "recall", "f1_score", "accuracy", "false_positive_rate", "false_negative_rate",
                 "specificity", "balanced_accuracy"]


def account_transitions(y_true: np.ndarray, single_flag: np.ndarray, shared_flag: np.ndarray) -> dict:
    y = np.asarray(y_true, dtype=bool)
    a = np.asarray(single_flag, dtype=bool)
    b = np.asarray(shared_flag, dtype=bool)
    return {
        "additional_mules_detected": int((y & ~a & b).sum()),
        "previously_detected_mules_missed": int((y & a & ~b).sum()),
        "mules_detected_in_both": int((y & a & b).sum()),
        "mules_missed_in_both": int((y & ~a & ~b).sum()),
        "new_false_positives": int((~y & ~a & b).sum()),
        "false_positives_removed": int((~y & a & ~b).sum()),
        "false_positives_in_both": int((~y & a & b).sum()),
    }


def differences(single: dict, shared: dict, transitions: dict, single_rings: dict | None,
                shared_rings: dict | None, ring_moves: dict | None) -> dict:
    """single/shared: {"confusion_matrix": {...}, "metrics": {...}} blocks of one population."""
    cs, ch = single["confusion_matrix"], shared["confusion_matrix"]
    out = {
        **transitions,
        "net_true_positive_change": ch["true_positives"] - cs["true_positives"],
        "false_positive_change": ch["false_positives"] - cs["false_positives"],
        "false_negative_change": ch["false_negatives"] - cs["false_negatives"],
        "flagged_change": ch["true_positives"] + ch["false_positives"] - cs["true_positives"] - cs["false_positives"],
    }
    for m in RATIO_METRICS:
        out[f"{m}_change_pp"] = percentage_points(single["metrics"][m], shared["metrics"][m])
    if single_rings is not None and shared_rings is not None:
        out["rings_with_flagged_member_change"] = (shared_rings["rings_with_flagged_member"]
                                                   - single_rings["rings_with_flagged_member"])
        out["fully_flagged_rings_change"] = shared_rings["fully_flagged"] - single_rings["fully_flagged"]
        out["structurally_matched_rings_change"] = (shared_rings["structurally_matched"]
                                                    - single_rings["structurally_matched"])
        out.update(ring_moves or {})
    return out


def ring_moves(single: dict[str, dict], shared: dict[str, dict]) -> dict:
    """Rings that changed category between the views (same ring IDs on both sides)."""
    def detected(r):
        return r["status"] in ("FULLY_FLAGGED", "PARTIALLY_FLAGGED")
    ids = sorted(set(single) & set(shared))
    return {
        "additional_rings_detected": sum(1 for r in ids if detected(shared[r]) and not detected(single[r])),
        "previously_detected_rings_missed": sum(1 for r in ids if detected(single[r]) and not detected(shared[r])),
        "additional_rings_structurally_matched": sum(
            1 for r in ids if shared[r]["structurally_matched"] and not single[r]["structurally_matched"]),
        "previously_matched_rings_lost": sum(
            1 for r in ids if single[r]["structurally_matched"] and not shared[r]["structurally_matched"]),
    }
