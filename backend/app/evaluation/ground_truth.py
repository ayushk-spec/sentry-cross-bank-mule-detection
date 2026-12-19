"""The single reader of the hidden ground truth table.

Ground truth has one row per (account, pattern, ring) participation for mule accounts and
one row with is_mule = False for every legitimate account. Labels are aggregated to one
row per account here, so an account in two patterns or two rings is counted once in
account-level metrics.
"""

import hashlib

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import GroundTruth

COLUMNS = ["account_id", "is_mule", "pattern_type", "ring_id"]


def load_rows(db: Session, simulation_id: str) -> pd.DataFrame:
    rows = db.execute(
        select(GroundTruth.account_id, GroundTruth.is_mule, GroundTruth.pattern_type, GroundTruth.ring_id)
        .where(GroundTruth.simulation_id == simulation_id)
    ).all()
    return pd.DataFrame(rows, columns=COLUMNS)


def fingerprint(rows: pd.DataFrame) -> str:
    """Changes whenever any label row changes; part of every evaluation cache key."""
    lines = sorted("|".join("" if v is None or v != v else str(v) for v in r)
                   for r in rows[COLUMNS].itertuples(index=False, name=None))
    data = "\n".join(lines)
    return hashlib.sha256(data.encode()).hexdigest()[:16]


def aggregate_labels(rows: pd.DataFrame) -> pd.DataFrame:
    """One row per account: is_mule, consistent, patterns, rings.

    An account with both mule and legitimate rows is inconsistent and is excluded from
    evaluation rather than guessed. Duplicate rows collapse to one account."""
    if rows.empty:
        return pd.DataFrame(columns=["is_mule", "consistent", "patterns", "rings"]).rename_axis("account_id")
    grouped = rows.groupby("account_id", sort=True)
    any_mule = grouped["is_mule"].max().astype(bool)
    all_mule = grouped["is_mule"].min().astype(bool)
    patterns = grouped["pattern_type"].agg(lambda s: frozenset(x for x in s if isinstance(x, str)))
    rings = grouped["ring_id"].agg(lambda s: frozenset(x for x in s if isinstance(x, str)))
    out = pd.DataFrame({"is_mule": any_mule, "consistent": any_mule == all_mule,
                        "patterns": patterns, "rings": rings})
    # A legitimate row must not carry a pattern or ring; a mule needs at least one pattern.
    out.loc[~out["is_mule"] & ((out["patterns"].map(len) > 0) | (out["rings"].map(len) > 0)), "consistent"] = False
    out.loc[out["is_mule"] & (out["patterns"].map(len) == 0), "consistent"] = False
    return out


def rings(rows: pd.DataFrame) -> pd.DataFrame:
    """One row per planted ring: pattern and member account IDs (sorted)."""
    part = rows[rows["is_mule"].astype(bool) & rows["ring_id"].notna()]
    if part.empty:
        return pd.DataFrame(columns=["pattern", "members"]).rename_axis("ring_id")
    grouped = part.groupby("ring_id", sort=True)
    return pd.DataFrame({
        "pattern": grouped["pattern_type"].agg(lambda s: s.mode().iloc[0] if s.notna().any() else None),
        "members": grouped["account_id"].agg(lambda s: tuple(sorted(set(s)))),
    })
