"""Engine B: graph detection with NetworkX.

1. Build a directed graph: nodes are accounts, one edge per (sender, receiver) pair with
   aggregated attributes. Individual transactions stay in the transaction table.
2. Graph features: degrees, weighted degrees, unique neighbours, cross-bank edges,
   counterparty-bank diversity, PageRank, local clustering, Louvain community.
3. Stage 1, pattern indicators (0-1) from flows and timing:
     GAT  many distinct senders, then most of it forwarded within hours
     RBF  a funded burst of transfers to many new receivers within 2 hours
     CAL  the account sits on a time-ordered cycle of large transfers (bounded search)
     CBL  cross-bank inflow relayed onward to a third bank within hours
4. Stage 2, network context: share of the account's flow value that involves accounts
   whose stage-1 evidence is strong. Uses stage-1 values only, so scores never feed back
   into themselves.

graph_score = 100 * min(1, 0.85 * noisy_or(GAT, RBF, CAL, CBL) + 0.30 * context)

Degree and centrality are reported as features but are not scored on their own, so a busy
merchant is not suspicious just for being busy.
"""

from dataclasses import dataclass, field

import networkx as nx
import numpy as np
import pandas as pd

from app.engines.detection_config import DEFAULT_CONFIG, DetectionConfig
from app.engines.feature_extractor import NS_PER_HOUR, FeatureSet, ScopeInput, _ns, extract_features, node_blocks

PATTERNS = ["gat", "rbf", "cal", "cbl"]


@dataclass
class GraphResult:
    scores: pd.DataFrame  # per scored node: graph_score, ind_*, contrib_*, context
    features: pd.DataFrame  # per scored node: graph features
    graph: nx.DiGraph
    communities: dict[str, str]  # node -> cluster id, for every node in the graph
    community_sizes: dict[str, int]
    evidence: dict[str, dict] = field(default_factory=dict)  # node -> pattern -> evidence


def build_graph(tx: pd.DataFrame, accounts: pd.DataFrame, as_of: pd.Timestamp) -> nx.DiGraph:
    g = nx.DiGraph()
    known = accounts.drop_duplicates("node_id").set_index("node_id") if len(accounts) else None
    banks = pd.concat(
        [
            tx[["sender", "sender_bank_id"]].set_axis(["node", "bank"], axis=1),
            tx[["receiver", "receiver_bank_id"]].set_axis(["node", "bank"], axis=1),
        ]
    ).drop_duplicates("node").set_index("node")["bank"]
    nodes = set(banks.index)
    if known is not None:
        nodes |= set(known.index)
    records = known.to_dict("index") if known is not None else {}
    bank_map = banks.to_dict()
    for node in sorted(nodes):
        attrs = {"pseudonymous_id": node, "bank_id": bank_map.get(node), "account_type": "external",
                 "account_age_days": None, "attributes_visible": False}
        row = records.get(node)
        if row is not None:
            created = pd.to_datetime(row.get("account_created_at"), errors="coerce")
            attrs.update(
                bank_id=row.get("bank_id") or attrs["bank_id"],
                account_type=row.get("account_type") or "unknown",
                account_age_days=None if pd.isna(created) else float((as_of - created).days),
                attributes_visible=True,
            )
        g.add_node(node, **attrs)
    if len(tx):
        agg = tx.assign(cross=tx["sender_bank_id"] != tx["receiver_bank_id"]).groupby(
            ["sender", "receiver"], sort=True
        ).agg(
            total_amount=("amount", "sum"),
            transaction_count=("amount", "size"),
            first_timestamp=("timestamp", "min"),
            last_timestamp=("timestamp", "max"),
            cross_bank=("cross", "any"),
        )
        g.add_edges_from(
            (
                s,
                r,
                {
                    "total_amount": int(total),
                    "transaction_count": int(count),
                    "first_timestamp": first,
                    "last_timestamp": last,
                    "average_amount": float(total / count),
                    "cross_bank": bool(cross),
                },
            )
            for (s, r), total, count, first, last, cross in zip(
                agg.index, agg["total_amount"], agg["transaction_count"],
                agg["first_timestamp"], agg["last_timestamp"], agg["cross_bank"],
            )
        )
    return g


def louvain(g: nx.DiGraph, cfg: DetectionConfig) -> tuple[dict[str, str], dict[str, int]]:
    """Louvain on an undirected copy weighted by log1p(rupees moved). Cluster IDs are
    ordered by size, then by smallest member, so they are stable for a given scope."""
    ug = nx.Graph()
    ug.add_nodes_from(sorted(g.nodes))
    for s, r, d in g.edges(data=True):
        w = float(np.log1p(d["total_amount"] / 100))
        if ug.has_edge(s, r):
            ug[s][r]["weight"] += w
        else:
            ug.add_edge(s, r, weight=w)
    if ug.number_of_edges() == 0:
        parts = [{n} for n in ug.nodes]
    else:
        parts = nx.community.louvain_communities(
            ug, weight="weight", resolution=cfg.louvain_resolution, seed=cfg.louvain_seed
        )
    parts = sorted((sorted(p) for p in parts), key=lambda p: (-len(p), p[0]))
    mapping, sizes = {}, {}
    for i, members in enumerate(parts, start=1):
        cid = f"CL-{i:03d}"
        sizes[cid] = len(members)
        for m in members:
            mapping[m] = cid
    return mapping, sizes


def graph_features(g: nx.DiGraph, nodes: pd.Index, communities, sizes) -> pd.DataFrame:
    f = pd.DataFrame(index=nodes)
    present = [n for n in nodes if n in g]
    pr = nx.pagerank(g, weight="total_amount") if g.number_of_edges() else {}
    clustering = nx.clustering(g.to_undirected(as_view=False), nodes=present) if present else {}
    rows = {}
    for n in present:
        preds, succs = list(g.predecessors(n)), list(g.successors(n))
        w_in = sum(g[p][n]["total_amount"] for p in preds)
        w_out = sum(g[n][s]["total_amount"] for s in succs)
        own_bank = g.nodes[n].get("bank_id")
        bank_value: dict = {}
        cross_edges = 0
        for p in preds:
            b = g.nodes[p].get("bank_id")
            bank_value[b] = bank_value.get(b, 0) + g[p][n]["total_amount"]
            cross_edges += b != own_bank
        for s in succs:
            b = g.nodes[s].get("bank_id")
            bank_value[b] = bank_value.get(b, 0) + g[n][s]["total_amount"]
            cross_edges += b != own_bank
        values = np.array(list(bank_value.values()), dtype=float)
        if values.sum() > 0 and len(values) > 1:
            p_ = values / values.sum()
            diversity = float(-(p_ * np.log(p_)).sum() / np.log(len(values)))
        else:
            diversity = 0.0
        top3 = sorted((g[n][s]["total_amount"] for s in succs), reverse=True)[:3]
        rows[n] = {
            "in_degree": len(preds),
            "out_degree": len(succs),
            "weighted_in": w_in,
            "weighted_out": w_out,
            "unique_neighbours": len(set(preds) | set(succs)),
            "cross_bank_edges": cross_edges,
            "counterparty_bank_diversity": round(diversity, 4),
            "pagerank": pr.get(n, 0.0),
            "clustering": clustering.get(n, 0.0),
            "two_hop_reach_estimate": int(sum(g.degree(x) for x in set(preds) | set(succs))),
            "out_concentration_top3": (sum(top3) / w_out) if w_out > 0 else 0.0,
            "flow_balance": (min(w_in, w_out) / max(w_in, w_out)) if max(w_in, w_out) > 0 else 0.0,
        }
    f = f.join(pd.DataFrame.from_dict(rows, orient="index"))
    f = f.fillna({c: 0 for c in f.columns})
    f["cluster_id"] = [communities.get(n) for n in nodes]
    f["community_size"] = [sizes.get(communities.get(n), 0) for n in nodes]
    return f


def _gat(fs: FeatureSet, gf: pd.DataFrame, nodes) -> tuple[pd.Series, dict]:
    senders = fs.features["max_gather_senders"].reindex(nodes).fillna(0)
    conc = gf["out_concentration_top3"].reindex(nodes).fillna(0)
    strength = ((senders - 2) / 6).clip(0, 1) * (0.5 + 0.5 * conc)
    evidence = {}
    fwd = fs.outgoing[fs.outgoing["forward"]]
    best = fwd.loc[fwd.groupby("node")["gather_senders"].idxmax()] if len(fwd) else fwd
    best = best.set_index("node") if len(best) else best
    for n in strength.index[strength > 0]:
        if n in best.index:
            row = best.loc[n]
            evidence[n] = {
                "distinct_senders_in_window": int(row["gather_senders"]),
                "forwarded_amount": int(row["amount"]),
                "inflow_in_window": int(row["inflow_window"]),
                "hours_since_last_inflow": None if pd.isna(row["hold_hours"]) else round(float(row["hold_hours"]), 1),
                "forwarded_at": pd.Timestamp(row["timestamp"]).isoformat(),
                "top3_outgoing_share": round(float(conc[n]), 3),
            }
    return strength, evidence


def _rbf(fs: FeatureSet, nodes, cfg: DetectionConfig) -> tuple[pd.Series, dict]:
    p = cfg.patterns
    window = int(p.fanout_window_hours * NS_PER_HOUR)
    funding_window = int(p.fanout_funding_hours * NS_PER_HOUR)
    strength = pd.Series(0.0, index=nodes)
    evidence = {}
    node_set = set(nodes)
    legs = fs.legs
    is_out = (legs["direction"] == "out").to_numpy()
    ts_all = _ns(legs["timestamp"]) if len(legs) else np.array([], dtype=np.int64)
    amt_all = legs["amount"].to_numpy(dtype=np.int64)
    cp_all = legs["counterparty"].to_numpy()
    for n, a, b in node_blocks(legs):
        if n not in node_set:
            continue
        o = is_out[a:b]
        if o.sum() < 4:
            continue
        pos = np.flatnonzero(o) + a
        ipos = np.flatnonzero(~o) + a
        ot, rc, oa = ts_all[pos], cp_all[pos], amt_all[pos]
        it = ts_all[ipos]
        cum = np.concatenate([[0], np.cumsum(amt_all[ipos])])
        first_seen: dict = {}
        for idx, r in enumerate(rc):
            first_seen.setdefault(r, idx)
        ends = np.searchsorted(ot, ot + window, side="right")
        best = (0.0, None)
        for i in np.flatnonzero(ends - np.arange(len(ot)) >= 4):
            j = ends[i]
            receivers = set(rc[i:j])
            if len(receivers) < 4:
                continue
            burst = int(oa[i:j].sum())
            funding = cum[np.searchsorted(it, ot[i], side="right")] - cum[np.searchsorted(it, ot[i] - funding_window, side="right")]
            funded = funding >= 0.5 * burst
            repeat = sum(1 for r in receivers if first_seen[r] < i) / len(receivers)
            s = min(1.0, (len(receivers) - 3) / 5) * (1.0 if funded else 0.2) * (1 - repeat)
            if s > best[0]:
                best = (s, {
                    "distinct_receivers": len(receivers),
                    "window_minutes": round((ot[j - 1] - ot[i]) / 6e10, 1),
                    "burst_amount": burst,
                    "funding_in_prior_hours": int(funding),
                    "funded_by_recent_inflow": bool(funded),
                    "share_of_receivers_paid_before": round(repeat, 3),
                    "burst_started_at": pd.Timestamp(int(ot[i])).isoformat(),
                })
        if best[0] > 0:
            strength[n] = best[0]
            evidence[n] = best[1]
    return strength, evidence


def _cycles(fs: FeatureSet, nodes, cfg: DetectionConfig) -> tuple[pd.Series, dict]:
    """Bounded search: only large transfers (vs the sender's median amount), nodes that
    both send and receive such transfers, cycles up to cycle_max_length, and an
    enumeration cap. A cycle counts only if its hops can happen in time order with each
    hop within cycle_max_hop_hours of the previous one."""
    p = cfg.patterns
    tx = fs.transactions
    strength = pd.Series(0.0, index=nodes)
    evidence: dict = {}
    if tx.empty:
        return strength, evidence
    medians = pd.concat([tx[["sender", "amount"]].rename(columns={"sender": "n"}),
                         tx[["receiver", "amount"]].rename(columns={"receiver": "n"})]).groupby("n")["amount"].median()
    big = tx[tx["amount"] >= p.cycle_min_amount_vs_median * tx["sender"].map(medians)]
    if big.empty:
        return strength, evidence
    hops: dict = {}
    for (s, r), g in big.groupby(["sender", "receiver"]):
        hops[(s, r)] = (_ns(g["timestamp"]), g["amount"].to_numpy())
    h = nx.DiGraph(list(hops))
    changed = True
    while changed:  # keep only nodes that both send and receive large transfers
        drop = [n for n in h if h.in_degree(n) == 0 or h.out_degree(n) == 0]
        changed = bool(drop)
        h.remove_nodes_from(drop)
    max_gap = int(p.cycle_max_hop_hours * NS_PER_HOUR)
    counts: dict = {}
    for k, cycle in enumerate(nx.simple_cycles(h, length_bound=p.cycle_max_length)):
        if k >= p.cycle_enumeration_limit or len(cycle) < 3:
            if k >= p.cycle_enumeration_limit:
                break
            continue
        found = _timed_cycle(cycle, hops, max_gap)
        if found is None:
            continue
        for n in cycle:
            counts[n] = counts.get(n, 0) + 1
            evidence.setdefault(n, found)
    for n, c in counts.items():
        if n in strength.index:
            strength[n] = min(1.0, 0.6 + 0.2 * (c - 1))
    evidence = {n: e for n, e in evidence.items() if n in strength.index}
    for n in evidence:
        evidence[n] = {**evidence[n], "cycles_found": counts[n]}
    return strength, evidence


def _timed_cycle(cycle, hops, max_gap):
    k = len(cycle)
    for start in range(k):
        order = cycle[start:] + cycle[:start]
        first_times, first_amounts = hops[(order[0], order[1])]
        for t0, a0 in list(zip(first_times, first_amounts))[:5]:
            t, total, ok = t0, int(a0), True
            for i in range(1, k):
                times, amounts = hops[(order[i], order[(i + 1) % k])]
                nxt = np.searchsorted(times, t, side="right")
                if nxt >= len(times) or times[nxt] - t > max_gap:
                    ok = False
                    break
                t = times[nxt]
                total += int(amounts[nxt])
            if ok:
                return {"cycle_length": k, "path": order + [order[0]],
                        "hours_to_close": round((t - t0) / NS_PER_HOUR, 1),
                        "total_amount_moved": total,
                        "started_at": pd.Timestamp(t0).isoformat()}
    return None


def _relays(fs: FeatureSet, cfg: DetectionConfig) -> tuple[pd.Series, dict]:
    """Cross-bank inflow followed within relay_window_hours by a similar cross-bank
    outflow to a third bank. Counted for every visible account (used for chains)."""
    p = cfg.patterns
    legs = fs.legs[fs.legs["is_cross"]]
    inc = legs[legs["direction"] == "in"][["node", "timestamp", "amount", "cp_bank"]]
    out = legs[legs["direction"] == "out"][["node", "timestamp", "amount", "cp_bank", "counterparty"]]
    if inc.empty or out.empty:
        return pd.Series(dtype=float), {}
    merged = pd.merge_asof(
        out.sort_values("timestamp"),
        inc.rename(columns={"timestamp": "in_ts", "amount": "in_amount", "cp_bank": "source_bank"}).sort_values("in_ts"),
        left_on="timestamp",
        right_on="in_ts",
        by="node",
        direction="backward",
        tolerance=pd.Timedelta(hours=p.relay_window_hours),
    ).dropna(subset=["in_ts"])
    ratio = merged["amount"] / merged["in_amount"]
    relay = merged[(ratio >= p.relay_ratio_low) & (ratio <= p.relay_ratio_high) & (merged["cp_bank"] != merged["source_bank"])]
    counts = relay.groupby("node").size().astype(float)
    evidence = {}
    for n, g in relay.groupby("node"):
        row = g.iloc[0]
        evidence[n] = {
            "relay_events": int(len(g)),
            "example_in_amount": int(row["in_amount"]),
            "example_out_amount": int(row["amount"]),
            "source_bank": row["source_bank"],
            "destination_bank": row["cp_bank"],
            "hours_between": round((row["timestamp"] - row["in_ts"]).total_seconds() / 3600, 1),
            "relay_receivers": sorted(set(g["counterparty"]))[:5],
        }
    return counts, evidence


class GraphEngine:
    name = "graph"

    def __init__(self, config: DetectionConfig = DEFAULT_CONFIG):
        self.config = config

    def run(self, scope: ScopeInput, feature_set: FeatureSet | None = None) -> GraphResult:
        cfg = self.config
        fs = feature_set or extract_features(scope, cfg)
        nodes = fs.features.index
        g = build_graph(fs.transactions, scope.accounts, pd.Timestamp(scope.as_of))
        communities, sizes = louvain(g, cfg)
        gf = graph_features(g, nodes, communities, sizes)

        gat, ev_gat = _gat(fs, gf, nodes)
        rbf, ev_rbf = _rbf(fs, nodes, cfg)
        cal, ev_cal = _cycles(fs, nodes, cfg)
        relay_counts, ev_relay = _relays(fs, cfg)
        relay_strength = (relay_counts / 2).clip(0, 1)
        cbl = pd.Series(0.0, index=nodes)
        ev_cbl = {}
        for n in nodes:
            s = float(relay_strength.get(n, 0.0))
            if s <= 0:
                continue
            receivers = ev_relay[n]["relay_receivers"]
            chained = any(relay_strength.get(r, 0) > 0 for r in receivers)
            cbl[n] = s * (0.6 + 0.4 * chained)
            ev_cbl[n] = {**ev_relay[n], "next_hop_also_relays": bool(chained)}

        ind = pd.DataFrame({"gat": gat, "rbf": rbf, "cal": cal, "cbl": cbl}).fillna(0)
        stage1 = 1 - (1 - ind).prod(axis=1)  # noisy-OR: any one strong pattern is enough

        # Stage 2: value share of flows with scored accounts whose stage-1 evidence >= 0.5.
        strong = set(stage1.index[stage1 >= 0.5])
        context = pd.Series(0.0, index=nodes)
        for n in nodes:
            if n not in g:
                continue
            total = risky = 0
            for nb in list(g.predecessors(n)):
                v = g[nb][n]["total_amount"]
                total += v
                risky += v if nb in strong else 0
            for nb in list(g.successors(n)):
                v = g[n][nb]["total_amount"]
                total += v
                risky += v if nb in strong else 0
            context[n] = risky / total if total else 0.0

        gw = cfg.graph
        pattern_part = gw.pattern * stage1
        context_part = gw.context * context
        total = pattern_part + context_part
        scale = np.where(total > 1, 1 / total.where(total > 0, 1), 1.0)
        scores = pd.DataFrame(index=nodes)
        scores["graph_score"] = (100 * np.minimum(total, 1)).round(2)
        scores["stage1"] = stage1.round(4)
        scores["context"] = context.round(4)
        ind_sum = ind.sum(axis=1).where(lambda s: s > 0, 1)
        for name in PATTERNS:
            scores[f"ind_{name}"] = ind[name].round(4)
            # noisy-OR is not additive: pattern points are shared in proportion to strength
            scores[f"contrib_{name}"] = (100 * pattern_part * scale * ind[name] / ind_sum).round(2)
        scores["contrib_context"] = (100 * context_part * scale).round(2)

        evidence: dict = {}
        for name, ev in (("gat", ev_gat), ("rbf", ev_rbf), ("cal", ev_cal), ("cbl", ev_cbl)):
            for n, e in ev.items():
                evidence.setdefault(n, {})[name] = e
        return GraphResult(scores=scores, features=gf, graph=g, communities=communities,
                           community_sizes=sizes, evidence=evidence)
