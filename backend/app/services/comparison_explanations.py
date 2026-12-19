"""Deterministic, evidence-based explanations of why an account's result differs between
its own bank's view and the shared view. Every statement is built from stored scores,
indicators and features. No language model is involved.

Material-change limits are documented constants so that small numerical noise is never
presented as a finding.
"""

import math

SCORE_CHANGE = 5.0  # points of a 0-100 score
ANOMALY_CHANGE = 10.0  # points of the 0-100 anomaly score
INDICATOR_ON = 0.4  # same as the reason-code minimum strength
CONTEXT_CHANGE = 0.2  # change in share of value with high-evidence accounts
NO_CHANGE = 1.0  # |combined delta| below this counts as no material change

PATTERNS = {
    "gat": ("GAT", "Gather and transfer"),
    "rbf": ("RBF", "Rapid burst fan-out"),
    "cal": ("CAL", "Circular fund movement"),
    "cbl": ("CBL", "Cross-bank relay chain"),
}
GRAPH_FEATURES = {
    "in_degree", "out_degree", "weighted_in", "weighted_out", "unique_neighbours", "cross_bank_edges",
    "counterparty_bank_diversity", "pagerank", "clustering", "two_hop_reach_estimate",
    "out_concentration_top3", "flow_balance", "community_size",
}
IGNORED_FEATURES = {"cluster_id"}  # community IDs are local to each run and never compared


def _num(value):
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def _delta(a, b):
    a, b = _num(a), _num(b)
    return None if a is None or b is None else round(b - a, 4)


def feature_changes(single: dict, shared: dict) -> list[dict]:
    """Features whose stored value differs between the two runs, largest relative change first."""
    out = []
    for key in sorted(set(single) | set(shared)):
        if key in IGNORED_FEATURES:
            continue
        a, b = _num(single.get(key)), _num(shared.get(key))
        if a is None and b is None:
            continue
        if a is not None and b is not None and math.isclose(a, b, rel_tol=1e-4, abs_tol=1e-6):
            continue
        rel = abs(b - a) / max(abs(a), abs(b), 1e-9) if a is not None and b is not None else 1.0
        out.append({
            "feature": key,
            "group": "graph" if key in GRAPH_FEATURES else "behaviour",
            "single_bank": a,
            "shared": b,
            "delta": None if a is None or b is None else round(b - a, 6),
            "_rel": rel,
        })
    out.sort(key=lambda r: (-r["_rel"], r["feature"]))
    for r in out:
        r.pop("_rel")
    return out


def component_changes(single: dict, shared: dict) -> list[dict]:
    """Indicator (0-1) and contribution (points) changes between the runs."""
    out = []
    for key in sorted(set(single) | set(shared)):
        if not (key.startswith(("ind_", "contrib_")) or key in ("context", "stage1")):
            continue
        d = _delta(single.get(key), shared.get(key))
        if d is not None and abs(d) >= 0.01:
            out.append({"component": key, "single_bank": _num(single.get(key)),
                        "shared": _num(shared.get(key)), "delta": d})
    out.sort(key=lambda r: (-abs(r["delta"]), r["component"]))
    return out


def explain(*, status: str, single: dict, shared: dict, single_components: dict, shared_components: dict,
            single_features: dict, shared_features: dict, reach: dict, single_reasons: set[str],
            shared_reasons: set[str], single_cluster: dict | None, shared_cluster: dict | None) -> dict:
    """single/shared: behaviour_score, graph_score, anomaly_score, combined_score.
    reach: single_bank_reach_2hop, shared_reach_2hop, single_bank_counterparties, shared_counterparties.
    *_cluster: the account's stored community in that run (None if not stored)."""
    codes: list[dict] = []

    def add(code, title, detail, **evidence):
        codes.append({"code": code, "title": title, "detail": detail, "evidence": evidence})

    risk_delta = _delta(single.get("combined_score"), shared.get("combined_score"))
    graph_delta = _delta(single.get("graph_score"), shared.get("graph_score"))
    behaviour_delta = _delta(single.get("behaviour_score"), shared.get("behaviour_score"))
    anomaly_delta = _delta(single.get("anomaly_score"), shared.get("anomaly_score"))
    r1, r2 = reach.get("single_bank_reach_2hop"), reach.get("shared_reach_2hop")
    extra = (r2 - r1) if r1 is not None and r2 is not None else None

    if status == "INSUFFICIENT_DATA":
        return {"summary": "No comparison: a compatible result is missing in at least one view.",
                "codes": [], "metrics": {}, "feature_changes": [], "component_changes": []}

    if extra and extra > 0:
        add("ADDITIONAL_CONNECTIONS_VISIBLE", "Additional connected accounts became visible",
            f"Within 2 hops the account reaches {r2} accounts in the shared view versus {r1} in its own "
            f"bank's view ({extra} more). Direct counterparties are the same in both views "
            f"({reach.get('shared_counterparties')}), because a bank sees all of its own customers' transfers.",
            single_bank_reach_2hop=r1, shared_reach_2hop=r2, additional=extra)

    new_patterns, lost_patterns = [], []
    for key, (code, name) in PATTERNS.items():
        a = _num(single_components.get(f"ind_{key}")) or 0.0
        b = _num(shared_components.get(f"ind_{key}")) or 0.0
        if a < INDICATOR_ON <= b:
            new_patterns.append((code, name, a, b))
        elif b < INDICATOR_ON <= a:
            lost_patterns.append((code, name, a, b))
    for code, name, a, b in new_patterns:
        add("NEW_PATTERN_EVIDENCE", f"{name} ({code}) visible only in the shared view",
            f"{name} strength rose from {a:.2f} to {b:.2f} once other banks' transfers were included.",
            pattern=code, single_bank=round(a, 4), shared=round(b, 4))
    for code, name, a, b in lost_patterns:
        add("PATTERN_EVIDENCE_WEAKER", f"{name} ({code}) weaker in the shared view",
            f"{name} strength fell from {a:.2f} to {b:.2f} with the fuller transaction picture.",
            pattern=code, single_bank=round(a, 4), shared=round(b, 4))

    ctx_delta = _delta(single_components.get("context"), shared_components.get("context"))
    if ctx_delta is not None and abs(ctx_delta) >= CONTEXT_CHANGE:
        a, b = _num(single_components.get("context")), _num(shared_components.get("context"))
        word = "more" if ctx_delta > 0 else "less"
        add("NETWORK_CONTEXT_CHANGED", f"{word.capitalize()} value involves high-evidence accounts",
            f"Share of transaction value with accounts showing strong pattern evidence: {a:.0%} in the bank's "
            f"view, {b:.0%} in the shared view.", single_bank=a, shared=b)

    if graph_delta is not None and graph_delta >= SCORE_CHANGE:
        add("GRAPH_RISK_INCREASED", "Graph risk increased with multi-bank relationships",
            f"Graph score rose by {graph_delta:.1f} points ({single['graph_score']:.1f} to "
            f"{shared['graph_score']:.1f}).", delta=graph_delta)
    elif graph_delta is not None and graph_delta <= -SCORE_CHANGE:
        add("GRAPH_RISK_DECREASED", "Graph risk decreased with the fuller network",
            f"Graph score fell by {-graph_delta:.1f} points ({single['graph_score']:.1f} to "
            f"{shared['graph_score']:.1f}).", delta=graph_delta)

    s_susp = bool(shared_cluster and shared_cluster.get("is_suspicious") and shared_cluster.get("is_member"))
    b_susp = bool(single_cluster and single_cluster.get("is_suspicious") and single_cluster.get("is_member"))
    if s_susp and not b_susp:
        add("JOINED_SUSPICIOUS_COMMUNITY", "Part of a suspicious community in the shared view",
            f"In the shared view the account is a high-scoring member of community {shared_cluster['cluster_id']} "
            f"({shared_cluster['community_size']} accounts, {shared_cluster['suspicious_members']} scoring 50+, "
            f"{len(shared_cluster.get('banks_among_suspicious_members') or [])} bank(s)). Its own bank's view "
            f"shows no suspicious community around it.",
            cluster_id=shared_cluster["cluster_id"], community_size=shared_cluster["community_size"],
            suspicious_members=shared_cluster["suspicious_members"])
    elif b_susp and not s_susp:
        add("LEFT_SUSPICIOUS_COMMUNITY", "Not in a suspicious community in the shared view",
            "Its own bank's view groups it into a suspicious community, but the shared view does not.",
            single_bank_cluster_id=single_cluster["cluster_id"])

    if anomaly_delta is not None and abs(anomaly_delta) >= ANOMALY_CHANGE:
        add("ANOMALY_BASELINE_CHANGED", "Behaviour compared with a different population",
            f"The Isolation Forest anomaly score moved from {single['anomaly_score']:.1f} to "
            f"{shared['anomaly_score']:.1f}: the shared view compares the account with all banks' accounts, "
            f"its own bank's view only with that bank's accounts.", delta=anomaly_delta)

    feats = feature_changes(single_features, shared_features)
    behaviour_feats = [f for f in feats if f["group"] == "behaviour"]
    if behaviour_feats:
        names = ", ".join(f["feature"] for f in behaviour_feats[:4])
        add("BEHAVIOUR_FEATURE_CHANGED", "Behaviour features differ between views",
            f"Features computed differently with more visible data: {names}.",
            features=[f["feature"] for f in behaviour_feats])

    if risk_delta is not None and risk_delta <= -SCORE_CHANGE:
        drops = [c for c in component_changes(single_components, shared_components)
                 if c["component"].startswith("contrib_") and c["delta"] < 0]
        driver = drops[0]["component"].removeprefix("contrib_") if drops else "graph and behaviour evidence"
        add("RISK_REDUCED_WITH_CONTEXT", "Additional network context reduced the risk score",
            f"Combined score fell by {-risk_delta:.1f} points; the largest drop came from {driver}.",
            delta=risk_delta, largest_drop=driver)

    new_codes = sorted(shared_reasons - single_reasons)
    removed_codes = sorted(single_reasons - shared_reasons)

    if status == "NEWLY_FLAGGED":
        lead = "Crossed the threshold only in the shared view"
    elif status == "NO_LONGER_FLAGGED":
        lead = "Flagged by its own bank but below the threshold in the shared view"
    elif status == "FLAGGED_IN_BOTH":
        lead = "Flagged in both views"
    else:
        lead = "Below the threshold in both views"
    if risk_delta is not None and abs(risk_delta) < NO_CHANGE and not new_patterns and not lost_patterns:
        add("NO_MATERIAL_CHANGE", "No material change", "Scores differ by less than 1 point between views.",
            delta=risk_delta)
        detail = "scores are practically the same in both views."
    else:
        drivers = [c["title"].lower() for c in codes if c["code"] not in ("BEHAVIOUR_FEATURE_CHANGED",)]
        detail = (f"combined score {'+' if (risk_delta or 0) >= 0 else ''}{risk_delta:.1f} points"
                  + (f"; {drivers[0]}." if drivers else "."))
    summary = f"{lead}: {detail}"

    metrics = {
        "single_bank_connections_2hop": r1,
        "shared_connections_2hop": r2,
        "additional_connections_2hop": extra,
        "direct_counterparties": reach.get("shared_counterparties"),
        "single_bank_graph_score": _num(single.get("graph_score")),
        "shared_graph_score": _num(shared.get("graph_score")),
        "graph_score_delta": graph_delta,
        "single_bank_behaviour_score": _num(single.get("behaviour_score")),
        "shared_behaviour_score": _num(shared.get("behaviour_score")),
        "behaviour_score_delta": behaviour_delta,
        "anomaly_score_delta": anomaly_delta,
        "risk_delta": risk_delta,
        "new_reason_codes": new_codes,
        "removed_reason_codes": removed_codes,
    }
    return {"summary": summary, "codes": codes, "metrics": metrics, "feature_changes": feats,
            "component_changes": component_changes(single_components, shared_components)}
