"""Observable per-account features, shared by the behaviour and graph engines.

Input is a ScopeInput: the transactions one visibility scope can see, with every account
identified by its pseudonymous ID, plus the account attributes that scope may see. The
extractor never receives labels, raw account IDs or generator metadata.

Chronology: every transaction at or after `as_of` is dropped first, and every rolling
measure only looks backwards, so a feature for time T never uses data from after T.

Holding time and forwarding are estimates. Money is fungible, so a specific rupee cannot
be traced through an account. We use two transparent approximations instead:
- holding_hours: for each outgoing transfer, the time since the latest incoming transfer
  before it. The account's value is the median over its outgoing transfers.
- forwarding: an outgoing transfer counts as forwarding when its amount is 50-110% of
  everything the account received in the preceding 48 hours.
  forward_share = forwarded value / total outgoing value.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.engines.detection_config import DEFAULT_CONFIG, DetectionConfig

NS_PER_HOUR = 3_600 * 10**9
NS_PER_DAY = 24 * NS_PER_HOUR

TX_COLUMNS = [
    "transaction_id", "timestamp", "sender", "receiver", "sender_bank_id",
    "receiver_bank_id", "amount", "device_id", "location",
]
ACCOUNT_COLUMNS = ["node_id", "bank_id", "account_type", "account_created_at"]


@dataclass
class ScopeInput:
    """Everything one visibility scope may see. Node IDs are pseudonymous."""

    transactions: pd.DataFrame
    accounts: pd.DataFrame  # attributes of accounts visible to this scope
    scored_nodes: list[str]  # accounts this scope is allowed to score
    period_start: pd.Timestamp
    as_of: pd.Timestamp  # analysis time: nothing at or after it is used
    label: str = "scope"


@dataclass
class FeatureSet:
    transactions: pd.DataFrame  # cleaned, chronological, before as_of
    legs: pd.DataFrame  # one row per (account, transaction side)
    outgoing: pd.DataFrame  # outgoing legs annotated with hold / inflow / forwarding
    features: pd.DataFrame  # one row per scored node
    fingerprints: dict[str, dict]
    windows: dict
    data_quality: dict = field(default_factory=dict)


def _ns(series: pd.Series) -> np.ndarray:
    return series.to_numpy(dtype="datetime64[ns]").astype(np.int64)


def clean_transactions(df: pd.DataFrame, as_of: pd.Timestamp) -> tuple[pd.DataFrame, dict]:
    df = df.reindex(columns=TX_COLUMNS).copy()
    total = len(df)
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    valid = (
        df["timestamp"].notna()
        & df["amount"].notna()
        & np.isfinite(df["amount"].astype(float))
        & (df["amount"] > 0)
        & df["sender"].notna()
        & df["receiver"].notna()
        & (df["sender"] != df["receiver"])
    )
    invalid = int((~valid).sum())
    df = df[valid]
    future = int((df["timestamp"] >= as_of).sum())
    df = df[df["timestamp"] < as_of]
    df = df.sort_values(["timestamp", "transaction_id"], kind="stable").reset_index(drop=True)
    df["amount"] = df["amount"].astype(np.int64)
    return df, {"input_transactions": total, "invalid_dropped": invalid, "after_as_of_dropped": future}


def build_legs(tx: pd.DataFrame) -> pd.DataFrame:
    """Each transaction becomes an 'out' leg for the sender and an 'in' leg for the
    receiver. Device and location belong to the initiator, so only out legs carry them."""
    out = pd.DataFrame(
        {
            "node": tx["sender"].to_numpy(),
            "direction": "out",
            "counterparty": tx["receiver"].to_numpy(),
            "cp_bank": tx["receiver_bank_id"].to_numpy(),
            "own_bank": tx["sender_bank_id"].to_numpy(),
            "amount": tx["amount"].to_numpy(),
            "timestamp": tx["timestamp"].to_numpy(),
            "device": tx["device_id"].to_numpy(),
            "location": tx["location"].to_numpy(),
            "txn": tx["transaction_id"].to_numpy(),
        }
    )
    inc = pd.DataFrame(
        {
            "node": tx["receiver"].to_numpy(),
            "direction": "in",
            "counterparty": tx["sender"].to_numpy(),
            "cp_bank": tx["sender_bank_id"].to_numpy(),
            "own_bank": tx["receiver_bank_id"].to_numpy(),
            "amount": tx["amount"].to_numpy(),
            "timestamp": tx["timestamp"].to_numpy(),
            "device": None,
            "location": None,
            "txn": tx["transaction_id"].to_numpy(),
        }
    )
    legs = pd.concat([out, inc], ignore_index=True)
    legs["is_cross"] = legs["cp_bank"] != legs["own_bank"]
    return legs.sort_values(["node", "timestamp", "txn"], kind="stable").reset_index(drop=True)


def node_blocks(legs: pd.DataFrame):
    """(node, start, end) for each contiguous block of a node-sorted legs frame."""
    nodes = legs["node"].to_numpy()
    if len(nodes) == 0:
        return []
    starts = np.flatnonzero(np.r_[True, nodes[1:] != nodes[:-1]])
    ends = np.r_[starts[1:], len(nodes)]
    return [(nodes[a], a, b) for a, b in zip(starts, ends)]


def annotate_outgoing(legs: pd.DataFrame, cfg: DetectionConfig) -> pd.DataFrame:
    """For every outgoing leg: hours since the latest prior inflow, inflow in the
    preceding window, forwarding flag and distinct senders in the gather window."""
    p = cfg.patterns
    window = int(p.forward_window_hours * NS_PER_HOUR)
    gather = int(p.gather_window_hours * NS_PER_HOUR)
    n = len(legs)
    is_out = (legs["direction"] == "out").to_numpy()
    ts = _ns(legs["timestamp"]) if n else np.array([], dtype=np.int64)
    amount = legs["amount"].to_numpy(dtype=np.int64)
    cps = legs["counterparty"].to_numpy()
    hold = np.full(n, np.nan)
    inflow = np.zeros(n, dtype=np.int64)
    forward = np.zeros(n, dtype=bool)
    gather_senders = np.zeros(n, dtype=np.int64)
    for _, a, b in node_blocks(legs):
        o = is_out[a:b]
        if not o.any():
            continue
        pos = np.flatnonzero(o) + a
        ipos = np.flatnonzero(~o) + a
        ot, it = ts[pos], ts[ipos]
        cum = np.concatenate([[0], np.cumsum(amount[ipos])])
        hi = np.searchsorted(it, ot, side="right")  # inflows at or before the transfer
        lo = np.searchsorted(it, ot - window, side="right")
        lo_g = np.searchsorted(it, ot - gather, side="right")
        inf = cum[hi] - cum[lo]
        inflow[pos] = inf
        if len(it):
            hold[pos] = np.where(hi > 0, (ot - it[np.maximum(hi - 1, 0)]) / NS_PER_HOUR, np.nan)
        amounts = amount[pos]
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(inf > 0, amounts / np.where(inf > 0, inf, 1), np.inf)
        fwd = (ratio >= p.forward_ratio_low) & (ratio <= p.forward_ratio_high)
        forward[pos] = fwd
        senders = cps[ipos]
        for k in np.flatnonzero(fwd):
            gather_senders[pos[k]] = len(set(senders[lo_g[k] : hi[k]]))
    out = legs.loc[is_out, ["node", "timestamp", "amount", "counterparty"]].copy()
    out["hold_hours"] = hold[is_out]
    out["inflow_window"] = inflow[is_out]
    out["forward"] = forward[is_out]
    out["gather_senders"] = gather_senders[is_out]
    return out.reset_index(drop=True)


def analysis_windows(period_start: pd.Timestamp, as_of: pd.Timestamp, cfg: DetectionConfig) -> dict:
    """Recent and baseline windows in whole days, adapted to short periods."""
    n_days = max(1, int(np.ceil((as_of - period_start) / pd.Timedelta(days=1))))
    recent = min(cfg.windows.recent_days, max(1, n_days // 4))
    baseline = min(cfg.windows.baseline_days, n_days - recent)
    return {
        "n_days": n_days,
        "recent_days": recent,
        "baseline_days": baseline,
        "recent_start": period_start + pd.Timedelta(days=n_days - recent),
        "baseline_start": period_start + pd.Timedelta(days=n_days - recent - baseline),
        "period_start": period_start,
        "as_of": as_of,
    }


def _daily_matrix(legs: pd.DataFrame, nodes: pd.Index, period_start, n_days: int) -> np.ndarray:
    matrix = np.zeros((len(nodes), n_days), dtype=np.float64)
    pos = nodes.get_indexer(legs["node"])
    keep = pos >= 0
    day = ((_ns(legs["timestamp"]) - pd.Timestamp(period_start).value) // NS_PER_DAY).astype(np.int64)
    keep &= (day >= 0) & (day < n_days)
    np.add.at(matrix, (pos[keep], day[keep]), 1.0)
    return matrix


def _burst(matrix: np.ndarray, creation_day: np.ndarray, w: dict, cfg: DetectionConfig):
    """Largest ratio of a recent window's daily rate to the daily rate of the window just
    before it, scanning every day. Only past data is compared with each window."""
    n_nodes, n_days = matrix.shape
    recent = w["recent_days"]
    baseline = w["baseline_days"]
    min_base = cfg.windows.min_baseline_days
    smooth = cfg.windows.rate_smoothing
    empty = np.full(n_nodes, np.nan)
    ends = np.arange(recent + min_base, n_days + 1)
    if n_nodes == 0 or len(ends) == 0 or baseline < min_base:
        return empty, np.full(n_nodes, -1), empty, empty
    cum = np.concatenate([np.zeros((n_nodes, 1)), np.cumsum(matrix, axis=1)], axis=1)
    base_start = np.maximum(np.maximum(ends - recent - baseline, 0)[None, :], creation_day[:, None])
    base_start = np.minimum(base_start, (ends - recent)[None, :])
    base_days = (ends - recent)[None, :] - base_start
    recent_count = cum[:, ends] - cum[:, ends - recent]
    base_count = cum[:, ends - recent] - np.take_along_axis(cum, base_start, axis=1)
    valid = (base_days >= min_base) & (recent_count >= cfg.windows.burst_min_recent_transactions)
    with np.errstate(divide="ignore", invalid="ignore"):
        recent_rate = recent_count / recent
        base_rate = np.where(base_days > 0, base_count / np.maximum(base_days, 1), 0.0)
        ratio = (recent_rate + smooth) / (base_rate + smooth)
    ratio = np.where(valid, ratio, -np.inf)
    best = np.argmax(ratio, axis=1)
    best_ratio = ratio[np.arange(n_nodes), best]
    has = np.isfinite(best_ratio)
    peak_end = np.where(has, ends[best], -1)
    return (
        np.where(has, best_ratio, np.nan),
        peak_end,
        np.where(has, recent_rate[np.arange(n_nodes), best], np.nan),
        np.where(has, base_rate[np.arange(n_nodes), best], np.nan),
    )


def _window_stats(legs, outgoing, matrix, nodes, start, end, day_lo, day_hi, days_eff):
    sel = legs[(legs["timestamp"] >= start) & (legs["timestamp"] < end)]
    by = sel.groupby("node")
    inc = sel[sel["direction"] == "in"].groupby("node")["amount"].sum()
    out = sel[sel["direction"] == "out"].groupby("node")["amount"].sum()
    osel = outgoing[(outgoing["timestamp"] >= start) & (outgoing["timestamp"] < end)]
    hold = osel.groupby("node")["hold_hours"].median()
    fwd = osel[osel["forward"]].groupby("node")["amount"].sum()
    stats = pd.DataFrame(index=nodes)
    stats["count"] = by.size().reindex(nodes).fillna(0)
    stats["avg_amount"] = by["amount"].mean().reindex(nodes)
    stats["counterparties"] = by["counterparty"].nunique().reindex(nodes).fillna(0)
    stats["banks"] = by["cp_bank"].nunique().reindex(nodes).fillna(0)
    stats["in_value"] = inc.reindex(nodes).fillna(0)
    stats["out_value"] = out.reindex(nodes).fillna(0)
    stats["hold"] = hold.reindex(nodes)
    stats["forwarded"] = fwd.reindex(nodes).fillna(0)
    sub = matrix[:, day_lo:day_hi] if day_hi > day_lo else np.zeros((len(nodes), 1))
    mean = sub.mean(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        stats["variability"] = np.where(mean > 0, sub.std(axis=1) / np.where(mean > 0, mean, 1), np.nan)
    stats["days"] = days_eff
    return stats


def _round(value, digits=2):
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return None
    return round(float(value), digits)


def _summary(row) -> dict:
    days = max(float(row["days"]), 1e-9)
    in_value = float(row["in_value"])
    out_value = float(row["out_value"])
    retention = None if in_value <= 0 else max(0.0, min(1.0, (in_value - out_value) / in_value))
    return {
        "window_days": _round(row["days"], 1),
        "transactions": int(row["count"]),
        "daily_transactions": _round(row["count"] / days, 3) if row["days"] > 0 else None,
        "average_amount": None if pd.isna(row["avg_amount"]) else int(round(row["avg_amount"])),  # paise
        "unique_counterparties": int(row["counterparties"]),
        "daily_unique_counterparties": _round(row["counterparties"] / days, 3) if row["days"] > 0 else None,
        "connected_banks": int(row["banks"]),
        "incoming_value": int(in_value),
        "outgoing_value": int(out_value),
        "retention_ratio": _round(retention, 3),
        "forwarded_share": _round(row["forwarded"] / out_value, 3) if out_value > 0 else None,
        "median_holding_hours": _round(row["hold"], 1),
        "activity_variability": _round(row["variability"], 3),
    }


def _changes(hist: dict, recent: dict) -> list[dict]:
    """Notable differences between the two windows (daily-normalised where relevant)."""
    changes = []

    def ratio_change(metric, label, low=0.5, high=2.0):
        h, r = hist.get(metric), recent.get(metric)
        if h is None or r is None:
            return
        if h == 0 and r > 0:
            changes.append({"metric": metric, "label": label, "historical": h, "recent": r,
                            "ratio": None, "direction": "new_activity"})
        elif h > 0:
            q = r / h
            if q >= high or q <= low:
                changes.append({"metric": metric, "label": label, "historical": h, "recent": r,
                                "ratio": round(q, 2), "direction": "increase" if q > 1 else "decrease"})

    ratio_change("daily_transactions", "Daily transactions")
    ratio_change("average_amount", "Average amount")
    ratio_change("daily_unique_counterparties", "Daily unique counterparties")
    ratio_change("median_holding_hours", "Median holding time", low=0.25, high=4.0)
    hb, rb = hist.get("connected_banks"), recent.get("connected_banks")
    if hb is not None and rb is not None and rb - hb >= 2:
        changes.append({"metric": "connected_banks", "label": "Connected banks", "historical": hb,
                        "recent": rb, "ratio": None, "direction": "increase"})
    hr, rr = hist.get("retention_ratio"), recent.get("retention_ratio")
    if hr is not None and rr is not None and abs(rr - hr) >= 0.3:
        changes.append({"metric": "retention_ratio", "label": "Retained share of inflows",
                        "historical": hr, "recent": rr, "ratio": None,
                        "direction": "increase" if rr > hr else "decrease"})
    return changes


def extract_features(scope: ScopeInput, cfg: DetectionConfig = DEFAULT_CONFIG) -> FeatureSet:
    as_of = pd.Timestamp(scope.as_of)
    period_start = pd.Timestamp(scope.period_start)
    tx, quality = clean_transactions(scope.transactions, as_of)
    legs = build_legs(tx)
    outgoing = annotate_outgoing(legs, cfg)
    nodes = pd.Index(sorted(set(scope.scored_nodes)), name="node")
    w = analysis_windows(period_start, as_of, cfg)

    accounts = scope.accounts.reindex(columns=ACCOUNT_COLUMNS).drop_duplicates("node_id").set_index("node_id")
    created = pd.to_datetime(accounts["account_created_at"], errors="coerce").reindex(nodes)
    start_ref = created.where(created > period_start, period_start).fillna(period_start)

    inc = legs[legs["direction"] == "in"]
    out = legs[legs["direction"] == "out"]
    by = legs.groupby("node")
    f = pd.DataFrame(index=nodes)
    f["in_count"] = inc.groupby("node").size().reindex(nodes).fillna(0)
    f["out_count"] = out.groupby("node").size().reindex(nodes).fillna(0)
    f["in_value"] = inc.groupby("node")["amount"].sum().reindex(nodes).fillna(0)
    f["out_value"] = out.groupby("node")["amount"].sum().reindex(nodes).fillna(0)
    f["avg_amount"] = by["amount"].mean().reindex(nodes)
    f["median_amount"] = by["amount"].median().reindex(nodes)
    std = by["amount"].std(ddof=0).reindex(nodes)
    f["amount_cv"] = (std / f["avg_amount"]).where(f["avg_amount"] > 0)
    f["unique_senders"] = inc.groupby("node")["counterparty"].nunique().reindex(nodes).fillna(0)
    f["unique_receivers"] = out.groupby("node")["counterparty"].nunique().reindex(nodes).fillna(0)
    f["connected_banks"] = by["cp_bank"].nunique().reindex(nodes).fillna(0)
    f["cross_bank_share"] = by["is_cross"].mean().reindex(nodes)
    f["account_age_days"] = (as_of - created).dt.total_seconds() / 86_400
    observed = ((as_of - start_ref).dt.total_seconds() / 86_400).clip(lower=1)
    f["observed_days"] = observed
    total = f["in_count"] + f["out_count"]
    f["tx_per_day"] = total / observed
    first = by["timestamp"].min().reindex(nodes)
    last = by["timestamp"].max().reindex(nodes)
    f["inactivity_days"] = ((as_of - last).dt.total_seconds() / 86_400).fillna(observed)

    # Longest idle gap (including the gap from observation start to first activity),
    # and how many legs followed within the reactivation window after that gap.
    gaps = legs[["node", "timestamp"]].copy()
    gaps["prev"] = gaps.groupby("node")["timestamp"].shift()
    gaps["prev"] = gaps["prev"].fillna(gaps["node"].map(start_ref))
    gaps["gap_days"] = (gaps["timestamp"] - gaps["prev"]).dt.total_seconds() / 86_400
    gaps = gaps[gaps["node"].isin(nodes)]
    if len(gaps):
        idx = gaps.groupby("node")["gap_days"].idxmax()
        best = gaps.loc[idx.to_numpy(), ["node", "timestamp", "gap_days"]].set_index("node")
    else:
        best = pd.DataFrame(columns=["timestamp", "gap_days"])
    f["max_gap_days"] = best["gap_days"].reindex(nodes).fillna(0).clip(lower=0)
    react = int(cfg.patterns.reactivation_window_hours * NS_PER_HOUR)
    after = pd.Series(0, index=nodes, dtype=np.int64)
    times_by_node = {n: _ns(g["timestamp"]) for n, g in legs[legs["node"].isin(best.index)].groupby("node")}
    for node, row in best.iterrows():
        t = times_by_node.get(node)
        if t is None:
            continue
        start = pd.Timestamp(row["timestamp"]).value
        after[node] = int(np.searchsorted(t, start + react, side="left") - np.searchsorted(t, start, side="left"))
    f["after_gap_transactions"] = after

    with np.errstate(divide="ignore", invalid="ignore"):
        hi = np.maximum(f["in_value"], f["out_value"])
        f["flow_ratio"] = np.where(hi > 0, np.minimum(f["in_value"], f["out_value"]) / np.where(hi > 0, hi, 1), 0.0)
    f["retention_ratio"] = ((f["in_value"] - f["out_value"]) / f["in_value"]).clip(0, 1).where(f["in_value"] > 0)
    og = outgoing.groupby("node")
    f["holding_hours_median"] = og["hold_hours"].median().reindex(nodes)
    forwarded = outgoing[outgoing["forward"]].groupby("node")
    f["forward_count"] = forwarded.size().reindex(nodes).fillna(0)
    f["forward_share"] = (forwarded["amount"].sum().reindex(nodes).fillna(0) / f["out_value"]).where(f["out_value"] > 0).fillna(0)
    f["max_gather_senders"] = og["gather_senders"].max().reindex(nodes).fillna(0)

    day = legs["timestamp"].dt.floor("D")
    f["max_daily_transactions"] = legs.groupby(["node", day]).size().groupby(level=0).max().reindex(nodes).fillna(0)
    if len(out):
        out_day = out["timestamp"].dt.floor("D")
        f["max_daily_locations"] = out.groupby(["node", out_day])["location"].nunique().groupby(level=0).max().reindex(nodes).fillna(0)
        f["distinct_devices"] = out.groupby("node")["device"].nunique().reindex(nodes).fillna(0)
        f["distinct_locations"] = out.groupby("node")["location"].nunique().reindex(nodes).fillna(0)
        users = out.groupby("device")["node"].nunique()
        dev = out[["node", "device"]].drop_duplicates()
        dev["others"] = dev["device"].map(users) - 1
        f["shared_device_accounts"] = dev.groupby("node")["others"].max().reindex(nodes).fillna(0)
    else:
        for col in ("max_daily_locations", "distinct_devices", "distinct_locations", "shared_device_accounts"):
            f[col] = 0.0

    matrix = _daily_matrix(legs, nodes, period_start, w["n_days"])
    creation_day = ((start_ref - period_start).dt.total_seconds() // 86_400).fillna(0).astype(int).clip(0, w["n_days"]).to_numpy()
    burst, peak_end, peak_recent, peak_base = _burst(matrix, creation_day, w, cfg)
    f["burst_ratio"] = burst
    f["burst_peak_end_day"] = peak_end

    # Fingerprint: final baseline window vs final recent window (non-overlapping).
    n_days, rd, bd = w["n_days"], w["recent_days"], w["baseline_days"]
    rec_lo, base_lo = n_days - rd, n_days - rd - bd
    base_days_eff = np.clip(rec_lo - np.maximum(base_lo, creation_day), 0, None).astype(float)
    rec_days_eff = np.clip(n_days - np.maximum(rec_lo, creation_day), 0, None).astype(float)
    hist_stats = _window_stats(legs, outgoing, matrix, nodes, w["baseline_start"], w["recent_start"], base_lo, rec_lo, base_days_eff)
    rec_stats = _window_stats(legs, outgoing, matrix, nodes, w["recent_start"], as_of, rec_lo, n_days, rec_days_eff)
    sufficient = base_days_eff >= cfg.windows.min_baseline_days
    f["history_sufficient"] = sufficient

    fingerprints: dict[str, dict] = {}
    hist_rows = hist_stats.to_dict("records")
    rec_rows = rec_stats.to_dict("records")
    for i, node in enumerate(nodes):
        hist = _summary(hist_rows[i])
        recent = _summary(rec_rows[i])
        peak = None
        if peak_end[i] >= 0:
            end_ts = period_start + pd.Timedelta(days=int(peak_end[i]))
            peak = {
                "window_start": (end_ts - pd.Timedelta(days=rd)).isoformat(),
                "window_end": end_ts.isoformat(),
                "recent_daily_transactions": _round(peak_recent[i], 3),
                "baseline_daily_transactions": _round(peak_base[i], 3),
                "ratio": _round(burst[i], 2),
            }
        fingerprints[node] = {
            "historical": hist,
            "recent": recent,
            "changes": _changes(hist, recent) if sufficient[i] else [],
            "history_sufficient": bool(sufficient[i]),
            "peak_activity_window": peak,
            "windows": {
                "baseline_start": w["baseline_start"].isoformat(),
                "recent_start": w["recent_start"].isoformat(),
                "as_of": as_of.isoformat(),
                "baseline_days": bd,
                "recent_days": rd,
            },
        }

    f["no_transactions"] = total == 0
    f["new_account"] = f["account_age_days"] < 30
    quality.update(
        {
            "used_transactions": len(tx),
            "scored_accounts": len(nodes),
            "scored_without_transactions": int(f["no_transactions"].sum()),
            "scored_with_insufficient_history": int((~f["history_sufficient"]).sum()),
            "accounts_without_attributes": int(created.isna().sum()),
        }
    )
    return FeatureSet(
        transactions=tx,
        legs=legs,
        outgoing=outgoing,
        features=f,
        fingerprints=fingerprints,
        windows=w,
        data_quality=quality,
    )
