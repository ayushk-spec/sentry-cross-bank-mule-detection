"""Reason codes built from calculated evidence. Wording describes potential risk only.

Each reason: code, title, description (built from the account's own values), severity,
source engine, evidence, and contribution = points of the combined score that come from
it. Graph pattern contributions are an approximation, because the noisy-OR combination
is not additive: pattern points are split in proportion to each pattern's strength.
"""

import pandas as pd

from app.engines.detection_config import DEFAULT_CONFIG, DetectionConfig

CATALOG = {
    "GAT": ("Gather and transfer pattern", "graph"),
    "RBF": ("Rapid burst fan-out", "graph"),
    "CAL": ("Circular fund movement", "graph"),
    "CBL": ("Cross-bank relay chain", "graph"),
    "NETWORK_CONTEXT": ("Transacts with high-evidence accounts", "graph"),
    "DMR": ("Sudden reactivation after dormancy", "behaviour"),
    "AEV": ("Abnormal event velocity", "behaviour"),
    "PASS_THROUGH": ("Rapid pass-through of funds", "behaviour"),
    "ACTIVITY_SURGE": ("Activity surge versus own history", "behaviour"),
    "SHARED_DEVICE": ("Device shared across accounts", "behaviour"),
    "LOCATION_SPREAD": ("Many locations in one day", "behaviour"),
    "BEHAVIOUR_ANOMALY": ("Unusual overall behaviour profile", "behaviour"),
    "SUSPICIOUS_CLUSTER": ("Member of a suspicious cluster", "graph"),
}


def _inr(paise) -> str:
    if paise is None or pd.isna(paise):
        return "n/a"
    return f"₹{float(paise) / 100:,.0f}"


def _num(value, digits=1):
    if value is None or pd.isna(value):
        return None
    return round(float(value), digits)


def severity(strength: float) -> str:
    return "high" if strength >= 0.75 else "medium" if strength >= 0.5 else "low"


def build_reasons(
    node: str,
    behaviour: pd.Series,
    graph: pd.Series,
    features: pd.Series,
    graph_features: pd.Series,
    fingerprint: dict,
    graph_evidence: dict,
    cluster: dict | None,
    cfg: DetectionConfig = DEFAULT_CONFIG,
) -> list[dict]:
    wb, wg = cfg.behaviour_weight, cfg.graph_weight
    min_s = cfg.reason_min_strength
    reasons: list[dict] = []
    hist, recent = fingerprint.get("historical", {}), fingerprint.get("recent", {})

    def add(code, strength, description, evidence, contribution):
        title, source = CATALOG[code]
        reasons.append({
            "code": code, "title": title, "description": description, "severity": severity(strength),
            "source": source, "strength": round(float(strength), 3),
            "contribution": round(float(contribution), 2), "evidence": evidence,
        })

    s = behaviour.get("ind_pass_through", 0)
    if s >= min_s:
        add("PASS_THROUGH", s,
            f"{features['forward_share'] * 100:.0f}% of outgoing value ({_inr(features['out_value'])} in total) "
            f"was sent on shortly after similar amounts arrived; median time since the previous inflow "
            f"was {_num(features['holding_hours_median'])} hours.",
            {"forward_share": _num(features["forward_share"], 3), "forwarding_transfers": int(features["forward_count"]),
             "outgoing_value": int(features["out_value"]), "incoming_value": int(features["in_value"]),
             "median_holding_hours": _num(features["holding_hours_median"]),
             "historical_retention_ratio": hist.get("retention_ratio"), "recent_retention_ratio": recent.get("retention_ratio")},
            wb * behaviour.get("contrib_pass_through", 0))

    s = behaviour.get("ind_activity_surge", 0)
    if s >= min_s:
        peak = fingerprint.get("peak_activity_window") or {}
        add("ACTIVITY_SURGE", s,
            f"In the 7 days to {str(peak.get('window_end', ''))[:10]} the account averaged "
            f"{peak.get('recent_daily_transactions')} transactions a day versus "
            f"{peak.get('baseline_daily_transactions')} a day in the period before "
            f"({peak.get('ratio')}x its own baseline).",
            {"peak_window": peak, "history_sufficient": fingerprint.get("history_sufficient")},
            wb * behaviour.get("contrib_activity_surge", 0))

    s = behaviour.get("ind_dormant_reactivation", 0)
    if s >= min_s:
        add("DMR", s,
            f"The account was idle for {features['max_gap_days']:.0f} days, then made "
            f"{int(features['after_gap_transactions'])} transactions within 48 hours of becoming active.",
            {"idle_days": _num(features["max_gap_days"]), "transactions_within_48h_after": int(features["after_gap_transactions"]),
             "account_age_days": _num(features["account_age_days"], 0),
             "historical_daily_transactions": hist.get("daily_transactions"),
             "recent_daily_transactions": recent.get("daily_transactions")},
            wb * behaviour.get("contrib_dormant_reactivation", 0))

    v, d, l = (behaviour.get(f"ind_{k}", 0) for k in ("velocity", "shared_device", "location_spread"))
    aev_strength = (v + max(d, l)) / 2
    aev_points = wb * sum(behaviour.get(f"contrib_{k}", 0) for k in ("velocity", "shared_device", "location_spread"))
    if v >= 0.3 and max(d, l) >= 0.5 and aev_strength >= min_s:
        add("AEV", aev_strength,
            f"Up to {int(features['max_daily_transactions'])} transactions in one day, initiated from a device used by "
            f"{int(features['shared_device_accounts'])} other account(s) and from up to "
            f"{int(features['max_daily_locations'])} locations in a day.",
            {"max_daily_transactions": int(features["max_daily_transactions"]),
             "shared_device_other_accounts": int(features["shared_device_accounts"]),
             "max_daily_locations": int(features["max_daily_locations"]),
             "distinct_devices": int(features["distinct_devices"])},
            aev_points)
    else:
        if d >= min_s:
            add("SHARED_DEVICE", d,
                f"A device this account uses also initiated transfers for {int(features['shared_device_accounts'])} other account(s).",
                {"shared_device_other_accounts": int(features["shared_device_accounts"]),
                 "distinct_devices": int(features["distinct_devices"])},
                wb * behaviour.get("contrib_shared_device", 0))
        if l >= min_s:
            add("LOCATION_SPREAD", l,
                f"Transfers were initiated from {int(features['max_daily_locations'])} different locations on one day.",
                {"max_daily_locations": int(features["max_daily_locations"])},
                wb * behaviour.get("contrib_location_spread", 0))

    s = behaviour.get("ind_anomaly", 0)
    if s >= min_s:
        add("BEHAVIOUR_ANOMALY", s,
            f"The account's overall behaviour profile is unusual compared with other accounts in this view "
            f"(anomaly score {behaviour.get('anomaly_score', 0):.0f}/100). This is a relative measure, not proof of wrongdoing.",
            {"anomaly_score": _num(behaviour.get("anomaly_score"))},
            wb * behaviour.get("contrib_anomaly", 0))

    descriptions = {
        "gat": lambda e: (f"Received from {e.get('distinct_senders_in_window')} distinct senders within 48 hours, then sent on "
                          f"{_inr(e.get('forwarded_amount'))} of the {_inr(e.get('inflow_in_window'))} that arrived."),
        "rbf": lambda e: (f"Sent {_inr(e.get('burst_amount'))} to {e.get('distinct_receivers')} accounts within "
                          f"{e.get('window_minutes')} minutes"
                          + (", shortly after a matching inflow." if e.get("funded_by_recent_inflow") else ".")),
        "cal": lambda e: (f"Part of a {e.get('cycle_length')}-account cycle where funds returned to their starting account "
                          f"within {e.get('hours_to_close')} hours ({e.get('cycles_found')} cycle(s) found)."),
        "cbl": lambda e: (f"{e.get('relay_events')} time(s) received a cross-bank transfer and passed a similar amount to "
                          f"another bank within {e.get('hours_between')} hours"
                          + ("; the next account repeats the relay." if e.get("next_hop_also_relays") else ".")),
    }
    for name, code in (("gat", "GAT"), ("rbf", "RBF"), ("cal", "CAL"), ("cbl", "CBL")):
        s = graph.get(f"ind_{name}", 0)
        if s >= min_s:
            e = graph_evidence.get(name, {})
            add(code, s, descriptions[name](e), e, wg * graph.get(f"contrib_{name}", 0))

    s = graph.get("context", 0)
    if s >= min_s:
        add("NETWORK_CONTEXT", s,
            f"{s * 100:.0f}% of this account's transaction value involves accounts that show strong pattern evidence.",
            {"high_evidence_flow_share": _num(s, 3), "unique_neighbours": int(graph_features.get("unique_neighbours", 0))},
            wg * graph.get("contrib_context", 0))

    if cluster and cluster.get("is_suspicious"):
        add("SUSPICIOUS_CLUSTER", 0.5,
            f"Belongs to community {cluster['cluster_id']}, where {len(cluster['suspicious_members'])} accounts have "
            f"elevated scores and transact directly with each other. Supporting context only; adds no points.",
            {"cluster_id": cluster["cluster_id"], "cluster_risk": cluster["cluster_risk"],
             "suspicious_members": len(cluster["suspicious_members"])},
            0.0)

    reasons.sort(key=lambda r: (-r["contribution"], -r["strength"], r["code"]))
    for i, r in enumerate(reasons):
        r["is_primary"] = i == 0 and r["contribution"] > 0
    return reasons
