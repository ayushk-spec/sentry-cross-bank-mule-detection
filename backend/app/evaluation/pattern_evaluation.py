"""Detection performance per planted pattern.

Two different questions per pattern:
1. Was a participating account flagged at all? (detection recall)
2. Did its reason codes name this specific pattern? (pattern identification)
An account can be correctly flagged while its pattern is named differently.
Accounts in several patterns count once per pattern here, and once in global metrics.
"""

import numpy as np
import pandas as pd

from app.evaluation.metrics import clean

PATTERNS = ["GAT", "DMR", "RBF", "CAL", "AEV", "CBL"]
PATTERN_NAMES = {"GAT": "Gather and Transfer", "DMR": "Dormant Account Reactivation",
                 "RBF": "Rapid Burst Fan-out", "CAL": "Circular Asset Layering",
                 "AEV": "Abnormal Event Velocity", "CBL": "Cross-Bank Layering"}


def view_block(part: pd.DataFrame, pattern: str, prefix: str, threshold: float) -> dict:
    scores = part[f"{prefix}score"].to_numpy(dtype=float)
    flagged = scores >= threshold
    n = len(part)
    n_flag = int(flagged.sum())
    named = np.array([pattern in r for r in part[f"{prefix}reasons"]], dtype=bool)
    primary = (part[f"{prefix}primary_reason"] == pattern).to_numpy()
    return {
        "flagged": n_flag,
        "missed": n - n_flag,
        "recall": clean(n_flag / n) if n else None,
        "average_risk_score": clean(scores.mean(), 2) if n else None,
        "median_risk_score": clean(np.median(scores), 2) if n else None,
        "flagged_with_pattern_reason": int((flagged & named).sum()),
        "pattern_reason_rate": clean((flagged & named).sum() / n_flag) if n_flag else None,
        "flagged_with_pattern_as_primary_reason": int((flagged & primary).sum()),
        "pattern_reason_present_any_score": int(named.sum()),
    }


def pattern_performance(frame: pd.DataFrame, threshold: float, views: dict[str, str]) -> list[dict]:
    """frame: evaluated mule accounts of the population, with a `patterns` column.
    views: {"single_bank": "sb_", "shared": "sh_"} column prefixes."""
    rows = []
    for pattern in PATTERNS:
        part = frame[frame["patterns"].map(lambda p, pat=pattern: pat in p)]
        n = len(part)
        item = {"pattern": pattern, "pattern_name": PATTERN_NAMES[pattern], "participating_accounts": n,
                "accounts_also_in_other_patterns": int((part["patterns"].map(len) > 1).sum()),
                "available": n > 0}
        for name, prefix in views.items():
            item[name] = view_block(part, pattern, prefix, threshold) if n else None
        if "single_bank" in views and "shared" in views and n:
            a, b = item["single_bank"]["recall"], item["shared"]["recall"]
            item["recall_change_pp"] = None if a is None or b is None else round((b - a) * 100, 4)
            item["additional_flagged_in_shared_view"] = item["shared"]["flagged"] - item["single_bank"]["flagged"]
        rows.append(item)
    return rows
