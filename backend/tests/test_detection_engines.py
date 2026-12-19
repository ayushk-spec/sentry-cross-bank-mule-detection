"""Unit tests for the detection engines on small hand-built scopes (no database)."""

import pandas as pd
import pytest

from app.engines.behaviour_engine import BehaviourEngine
from app.engines.detection_config import DEFAULT_CONFIG
from app.engines.feature_extractor import extract_features
from app.engines.graph_engine import GraphEngine, build_graph, louvain
from app.engines.reason_codes import build_reasons
from app.engines.risk_scorer import combine, is_flagged
from tests.engine_fixtures import AS_OF, START, ScopeBuilder

H = pd.Timedelta(hours=1)
D = pd.Timedelta(days=1)


def run_all(scope):
    fs = extract_features(scope)
    b = BehaviourEngine().run(scope, fs)
    g = GraphEngine().run(scope, fs)
    return fs, b, g, combine(b.scores, g.scores)


def gather_scope():
    """A population plus one account that gathers from 8 people and forwards within hours."""
    sb = ScopeBuilder(seed=1)
    people = sb.population()
    mule = sb.account("MULE", "BANK_A")
    collector = sb.account("COLL", "BANK_B")
    t0 = START + 40 * D
    for i, p in enumerate(people[:8]):
        sb.tx(t0 + i * 2 * H, p, mule, 1_500_000)
    sb.tx(t0 + 20 * H, mule, collector, 11_000_000)
    return sb, people


# ---------------------------------------------------------------- behaviour engine
def test_ordinary_accounts_score_low_and_deterministic():
    sb = ScopeBuilder(seed=3)
    people = sb.population()
    scope = sb.scope()
    _, b1, _, c1 = run_all(scope)
    _, b2, _, c2 = run_all(scope)
    pd.testing.assert_frame_equal(c1, c2)
    pd.testing.assert_frame_equal(b1.scores, b2.scores)
    assert (c1.loc[people, "combined_score"] < 50).all()
    assert (b1.scores.loc[people, "ind_pass_through"] < 0.4).all()


def test_gather_and_forward_is_detected():
    sb, _ = gather_scope()
    fs, b, g, c = run_all(sb.scope())
    assert b.scores.loc["MULE", "ind_pass_through"] >= 0.7
    assert g.scores.loc["MULE", "ind_gat"] >= 0.5
    assert c.loc["MULE", "combined_score"] > c.drop(index="MULE")["combined_score"].quantile(0.95)
    f = fs.features.loc["MULE"]
    assert f["max_gather_senders"] == 8
    assert f["forward_share"] == pytest.approx(1.0)


def test_sudden_activity_change_and_fingerprint():
    sb = ScopeBuilder(seed=4)
    sb.population(n=55)
    acct = sb.account("SURGE")
    shop = "PSHOP0"
    for d in range(0, 50, 5):
        sb.tx(START + d * D + 9 * H, acct, shop, 50_000)
    for i in range(30):
        sb.tx(AS_OF - 5 * D + i * 3 * H, acct, shop, 50_000)
    fs, b, _, _ = run_all(sb.scope())
    assert b.scores.loc["SURGE", "ind_activity_surge"] >= 0.5
    fp = fs.fingerprints["SURGE"]
    assert fp["history_sufficient"] is True
    assert fp["recent"]["daily_transactions"] > fp["historical"]["daily_transactions"]
    assert any(ch["metric"] == "daily_transactions" and ch["direction"] == "increase" for ch in fp["changes"])
    assert fp["peak_activity_window"]["ratio"] > 2


def test_insufficient_history_for_new_account():
    sb = ScopeBuilder(seed=5)
    sb.population(n=55)
    new = sb.account("NEW", created=AS_OF - 5 * D)
    for i in range(12):
        sb.tx(AS_OF - 4 * D + i * H, new, "PSHOP1", 30_000)
    fs, b, _, _ = run_all(sb.scope())
    assert fs.fingerprints["NEW"]["history_sufficient"] is False
    assert fs.fingerprints["NEW"]["changes"] == []
    assert b.scores.loc["NEW", "ind_activity_surge"] == 0
    assert bool(fs.features.loc["NEW", "new_account"]) is True


def test_empty_account_has_zero_scores():
    sb = ScopeBuilder(seed=6)
    sb.population(n=55)
    sb.account("EMPTY")
    fs, b, g, c = run_all(sb.scope())
    assert bool(fs.features.loc["EMPTY", "no_transactions"]) is True
    assert c.loc["EMPTY", "combined_score"] == 0
    assert b.scores.loc["EMPTY", "anomaly_score"] == 0
    assert fs.fingerprints["EMPTY"]["recent"]["transactions"] == 0


def test_invalid_rows_are_dropped_not_crashing():
    sb = ScopeBuilder(seed=7)
    sb.population(n=55)
    sb.account("X")
    sb.tx(START + D, "X", "P001", 10_000)
    scope = sb.scope()
    bad = pd.DataFrame([
        {**scope.transactions.iloc[0].to_dict(), "transaction_id": "B1", "timestamp": pd.NaT},
        {**scope.transactions.iloc[0].to_dict(), "transaction_id": "B2", "amount": -5},
        {**scope.transactions.iloc[0].to_dict(), "transaction_id": "B3", "amount": float("nan")},
        {**scope.transactions.iloc[0].to_dict(), "transaction_id": "B4", "receiver": scope.transactions.iloc[0]["sender"]},
    ])
    scope.transactions = pd.concat([scope.transactions, bad], ignore_index=True)
    fs, _, _, c = run_all(scope)
    assert fs.data_quality["invalid_dropped"] == 4
    assert c["combined_score"].between(0, 100).all()


def test_legitimate_merchant_not_flagged():
    """Many payers and regular settlement of most of the balance: busy, not suspicious."""
    sb = ScopeBuilder(seed=8)
    people = sb.population(n=80)
    shop = sb.account("BIGSHOP", account_type="merchant")
    corp = sb.account("CORP", account_type="payroll")
    rng = sb.rng
    balance = 0
    for day in range(60):
        for _ in range(6):
            amount = int(rng.integers(20_000, 300_000))
            sb.tx(START + day * D + float(rng.uniform(9, 20)) * H, people[int(rng.integers(len(people)))], shop, amount)
            balance += amount
        if day % 7 == 6:
            sb.tx(START + day * D + 21 * H, shop, corp, int(balance * 0.8))
            balance = int(balance * 0.2)
    _, b, g, c = run_all(sb.scope())
    assert c.loc["BIGSHOP", "combined_score"] < 50
    assert b.scores.loc["BIGSHOP", "ind_pass_through"] < 0.4
    assert g.scores.loc["BIGSHOP", "ind_gat"] < 0.5


def test_future_transactions_do_not_leak():
    sb, _ = gather_scope()
    as_of = START + 45 * D
    before = extract_features(sb.scope(as_of=as_of))
    sb.tx(START + 50 * D, "MULE", "COLL", 99_000_000)
    sb.tx(START + 50 * D, "P001", "MULE", 5_000_000)
    after = extract_features(sb.scope(as_of=as_of))
    pd.testing.assert_frame_equal(before.features, after.features)
    assert before.fingerprints == after.fingerprints


def test_identifiers_do_not_determine_risk():
    sb, _ = gather_scope()
    scope = sb.scope()
    _, _, _, c1 = run_all(scope)
    # Rename every node to a random-looking ID in a different sort order.
    mapping = {n: f"Z{(i * 7919) % 100_003:06d}" for i, n in enumerate(sorted(sb.accounts, reverse=True))}
    renamed = sb.scope()
    renamed.transactions = renamed.transactions.assign(
        sender=renamed.transactions["sender"].map(mapping), receiver=renamed.transactions["receiver"].map(mapping))
    renamed.accounts = renamed.accounts.assign(node_id=renamed.accounts["node_id"].map(mapping))
    renamed.scored_nodes = [mapping[n] for n in scope.scored_nodes]
    _, _, _, c2 = run_all(renamed)
    for node, new in mapping.items():
        assert c1.loc[node, "combined_score"] == pytest.approx(c2.loc[new, "combined_score"], abs=0.01)


# ---------------------------------------------------------------- graph engine
def test_graph_construction_aggregates_repeated_transfers():
    sb = ScopeBuilder()
    sb.account("A", "BANK_A")
    sb.account("B", "BANK_A")
    sb.account("C", "BANK_B")
    sb.tx(START + D, "A", "B", 100)
    sb.tx(START + 2 * D, "A", "B", 300)
    sb.tx(START + 3 * D, "A", "B", 200)
    sb.tx(START + 4 * D, "B", "C", 50)
    g = build_graph(sb.scope().transactions, sb.scope().accounts, AS_OF)
    assert g.number_of_edges() == 2
    e = g["A"]["B"]
    assert (e["total_amount"], e["transaction_count"], e["average_amount"]) == (600, 3, 200.0)
    assert e["first_timestamp"] == START + D and e["last_timestamp"] == START + 3 * D
    assert e["cross_bank"] is False and g["B"]["C"]["cross_bank"] is True
    for _, attrs in g.nodes(data=True):
        assert not {"is_mule", "ring_id", "pattern_type", "label"} & set(attrs)


def test_isolated_node_and_communities_are_stable():
    sb = ScopeBuilder()
    for grp in ("L", "R"):
        nodes = [sb.account(f"{grp}{i}") for i in range(5)]
        for i, a in enumerate(nodes):
            for b in nodes[i + 1:]:
                sb.tx(START + D, a, b, 1_000_000)
    sb.tx(START + 2 * D, "L0", "R0", 100)  # weak bridge
    sb.account("ALONE")
    scope = sb.scope()
    g = build_graph(scope.transactions, scope.accounts, AS_OF)
    m1, sizes1 = louvain(g, DEFAULT_CONFIG)
    m2, _ = louvain(g, DEFAULT_CONFIG)
    assert m1 == m2
    assert len({m1[f"L{i}"] for i in range(5)}) == 1 and len({m1[f"R{i}"] for i in range(5)}) == 1
    assert m1["L1"] != m1["R1"]
    assert sizes1[m1["ALONE"]] == 1
    result = GraphEngine().run(scope)
    assert result.scores.loc["ALONE", "graph_score"] == 0


def test_time_ordered_cycle_detected_but_not_out_of_order():
    def cycle_scope(times):
        sb = ScopeBuilder(seed=9)
        sb.population(n=50)
        for n, bank in (("CA", "BANK_A"), ("CB", "BANK_B"), ("CC", "BANK_C")):
            sb.account(n, bank)
            for d in range(0, 30, 3):  # ordinary small activity sets each account's median
                sb.tx(START + d * D, n, "PSHOP0", 20_000)
        for (s, r), t in zip((("CA", "CB"), ("CB", "CC"), ("CC", "CA")), times):
            sb.tx(t, s, r, 5_000_000)
        return sb.scope()

    t = START + 40 * D
    good = GraphEngine().run(cycle_scope([t, t + 3 * H, t + 6 * H]))
    assert (good.scores.loc[["CA", "CB", "CC"], "ind_cal"] > 0).all()
    assert good.evidence["CA"]["cal"]["cycle_length"] == 3
    bad = GraphEngine().run(cycle_scope([t + 10 * D, t, t - 10 * D]))  # cannot happen in order
    assert (bad.scores.loc[["CA", "CB", "CC"], "ind_cal"] == 0).all()


def test_funded_fanout_detected_and_recurring_payroll_not():
    sb = ScopeBuilder(seed=10)
    people = sb.population(n=60)
    hub = sb.account("HUB")
    t = START + 40 * D
    sb.tx(t, people[0], hub, 9_000_000)
    for i, r in enumerate(people[10:17]):
        sb.tx(t + (30 + 5 * i) * pd.Timedelta(minutes=1), hub, r, 1_200_000)
    payroll = sb.account("PAYROLL", account_type="payroll")
    for month in (5, 35):  # same staff every month, not funded just before
        for i, r in enumerate(people[20:35]):
            sb.tx(START + month * D + i * pd.Timedelta(minutes=3), payroll, r, 2_000_000)
    g = GraphEngine().run(sb.scope())
    assert g.scores.loc["HUB", "ind_rbf"] >= 0.5
    assert g.evidence["HUB"]["rbf"]["funded_by_recent_inflow"] is True
    assert g.scores.loc["PAYROLL", "ind_rbf"] < 0.3


def test_cross_bank_relay_chain():
    sb = ScopeBuilder(seed=11)
    sb.population(n=50)
    chain = [sb.account("R1", "BANK_A"), sb.account("R2", "BANK_B"), sb.account("R3", "BANK_C"), sb.account("R4", "BANK_D")]
    t = START + 30 * D
    sb.tx(t, "P001", "R1", 4_000_000)
    for i in range(3):
        t += 2 * H
        sb.tx(t, chain[i], chain[i + 1], int(4_000_000 * 0.95 ** (i + 1)))
    g = GraphEngine().run(sb.scope())
    assert g.scores.loc["R2", "ind_cbl"] > 0 and g.scores.loc["R3", "ind_cbl"] > 0
    assert g.evidence["R2"]["cbl"]["next_hop_also_relays"] is True


# ---------------------------------------------------------------- scoring and reasons
def test_combined_score_weights_range_and_missing_engine():
    b = pd.DataFrame({"behaviour_score": [80.0, 0.0, 100.0]}, index=["a", "b", "c"])
    g = pd.DataFrame({"graph_score": [40.0, 0.0, 100.0]}, index=["a", "b", "c"])
    c = combine(b, g)
    assert c.loc["a", "combined_score"] == 60.0
    assert c["combined_score"].between(0, 100).all()
    assert c.loc["c", "risk_level"] == "critical" and c.loc["b", "risk_level"] == "low"
    only_b = combine(b, None)
    assert only_b.loc["a", "combined_score"] == 40.0  # missing graph evidence counts as 0
    assert not only_b["evidence_complete"].any()
    with pytest.raises(ValueError):
        combine(None, None)


def test_threshold_controls_flag_not_score():
    assert DEFAULT_CONFIG.risk_level(72) == "high"
    assert is_flagged(72, 70) and not is_flagged(72, 80)
    assert DEFAULT_CONFIG.risk_level(72) == "high"  # unchanged by threshold choice
    bands = [DEFAULT_CONFIG.risk_level(s) for s in (0, 24.9, 25, 49.9, 50, 69.9, 70, 84.9, 85, 100)]
    assert bands == ["low", "low", "medium", "medium", "elevated", "elevated", "high", "high", "critical", "critical"]


def test_contributions_trace_to_scores_and_reasons_use_evidence():
    sb, _ = gather_scope()
    fs, b, g, c = run_all(sb.scope())
    row = b.scores.loc["MULE"]
    contribs = sum(row[f"contrib_{k}"] for k in ("anomaly", "pass_through", "activity_surge", "dormant_reactivation",
                                                 "velocity", "shared_device", "location_spread"))
    assert contribs == pytest.approx(row["behaviour_score"], abs=0.05)
    grow = g.scores.loc["MULE"]
    gsum = sum(grow[f"contrib_{k}"] for k in ("gat", "rbf", "cal", "cbl", "context"))
    assert gsum == pytest.approx(grow["graph_score"], abs=0.05)

    reasons = build_reasons("MULE", b.scores.loc["MULE"].to_dict(), g.scores.loc["MULE"].to_dict(),
                            fs.features.loc["MULE"].to_dict(), g.features.loc["MULE"].to_dict(),
                            fs.fingerprints["MULE"], g.evidence.get("MULE", {}), None)
    codes = {r["code"]: r for r in reasons}
    assert "PASS_THROUGH" in codes and "GAT" in codes
    assert codes["PASS_THROUGH"]["evidence"]["forward_share"] == pytest.approx(fs.features.loc["MULE", "forward_share"], abs=1e-3)
    assert codes["GAT"]["evidence"]["distinct_senders_in_window"] == 8
    assert sum(1 for r in reasons if r["is_primary"]) == 1
    assert sum(r["contribution"] for r in reasons) <= c.loc["MULE", "combined_score"] + 0.1


def test_velocity_device_location_not_double_counted_in_reasons():
    behaviour = {"ind_anomaly": 0, "ind_pass_through": 0, "ind_activity_surge": 0, "ind_dormant_reactivation": 0,
                 "ind_velocity": 0.8, "ind_shared_device": 1.0, "ind_location_spread": 1.0, "anomaly_score": 0,
                 "contrib_velocity": 8, "contrib_shared_device": 20, "contrib_location_spread": 10}
    features = {"max_daily_transactions": 26, "shared_device_accounts": 2, "max_daily_locations": 4,
                "distinct_devices": 1, "forward_share": 0, "out_value": 0, "in_value": 0, "forward_count": 0,
                "holding_hours_median": None, "max_gap_days": 0, "after_gap_transactions": 0, "account_age_days": 100}
    reasons = build_reasons("n", behaviour, {}, features, {}, {"historical": {}, "recent": {}}, {}, None)
    codes = [r["code"] for r in reasons]
    assert codes == ["AEV"]  # one combined reason, not three overlapping ones
    assert reasons[0]["contribution"] == pytest.approx(0.5 * (8 + 20 + 10))
